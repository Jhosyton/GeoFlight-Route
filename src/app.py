import os
import sys
import shutil
import subprocess
from pathlib import Path

import processar_voo

from PySide6.QtCore import QThread, QUrl, Signal, Qt
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def get_scale_factor():
    app = QApplication.instance()
    if not app:
        return 1.0
    screen = app.primaryScreen()
    if not screen:
        return 1.0
    dpi = screen.logicalDotsPerInch()
    return max(1.0, dpi / 96.0)


def fmt_num(valor, casas=1):
    if valor is None:
        return "--"
    return f"{valor:.{casas}f}".replace(".", ",")


def normalizar_caminho(caminho):
    if not caminho:
        return None
    try:
        return str(Path(caminho).expanduser().resolve())
    except Exception:
        return os.path.abspath(os.path.expanduser(str(caminho)))


def _ambiente_limpo_para_app_externo():
    env = os.environ.copy()

    # Em AppImage, processos externos podem herdar bibliotecas empacotadas
    # e falhar ao abrir navegador, leitor de PDF ou Google Earth.
    for chave in [
        "APPDIR",
        "APPIMAGE",
        "ARGV0",
        "OWD",
        "PYTHONHOME",
        "PYTHONPATH",
        "QT_PLUGIN_PATH",
        "QML2_IMPORT_PATH",
    ]:
        env.pop(chave, None)

    env["LD_LIBRARY_PATH"] = ""
    return env


def abrir_arquivo_sistema(caminho_arquivo):
    caminho = normalizar_caminho(caminho_arquivo)
    if not caminho:
        return False, "Nenhum arquivo foi informado para abertura."

    if not os.path.exists(caminho):
        return False, f"Arquivo não encontrado:\n{caminho}"

    try:
        if sys.platform.startswith("linux"):
            env_limpo = _ambiente_limpo_para_app_externo()
            candidatos = [
                ["xdg-open", caminho],
                ["gio", "open", caminho],
                ["kioclient5", "exec", caminho],
                ["kde-open5", caminho],
                ["kde-open", caminho],
                ["gnome-open", caminho],
            ]

            erros = []
            for comando in candidatos:
                executavel = comando[0]
                if shutil.which(executavel):
                    try:
                        proc = subprocess.Popen(
                            comando,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL,
                            start_new_session=True,
                            env=env_limpo,
                            close_fds=True,
                        )
                        try:
                            _, stderr = proc.communicate(timeout=1.5)
                            if proc.returncode in (0, None):
                                return True, None
                            err = (stderr or b"",)
                        except subprocess.TimeoutExpired:
                            return True, None
                        erros.append(f"{' '.join(comando)} -> código {proc.returncode}")
                    except Exception as e:
                        erros.append(f"{' '.join(comando)} -> {e}")
                        continue

            detalhe = "\n".join(erros) if erros else "Nenhum lançador gráfico encontrado."
            return False, (
                "Não foi possível abrir o arquivo no aplicativo padrão do Linux.\n\n"
                f"Arquivo: {caminho}\n\nDetalhes:\n{detalhe}"
            )

        if os.name == "nt":
            os.startfile(caminho)
            return True, None

        if sys.platform == "darwin":
            subprocess.Popen(["open", caminho], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, None

        return False, f"Sistema operacional não suportado: {sys.platform}"

    except Exception as e:
        return False, f"Falha ao abrir arquivo:\n{e}"


class Worker(QThread):
    finished = Signal(str, str, str, object)
    error = Signal(str)

    def __init__(self, pasta, estilo):
        super().__init__()
        self.pasta = pasta
        self.estilo = estilo

    def run(self):
        try:
            kml, html, pdf, metricas = processar_voo.processar(self.pasta, self.estilo)
            self.finished.emit(kml, html, pdf, metricas)
        except Exception as e:
            self.error.emit(str(e))


class App(QWidget):
    def __init__(self):
        super().__init__()

        self.scale = get_scale_factor()

        self.pasta = None
        self.kml_path = None
        self.html_path = None
        self.pdf_path = None

        self.cores = {
            "cor_rota": "#16d9ff",
            "cor_pontos": "#ffb300",
            "cor_poligono": "#16d9ff",
        }

        self.setWindowTitle("GeoFlight Route Ver. 2.3")
        self.resize(int(1560 * self.scale), int(980 * self.scale))
        self.setMinimumSize(int(1400 * self.scale), int(880 * self.scale))

        self._aplicar_estilo_global()
        self._montar_ui()
        self._carregar_placeholder_inicial()

    def _aplicar_estilo_global(self):
        fonte_base = int(11 * self.scale)
        self.setFont(QFont("Arial", fonte_base))

        self.setStyleSheet(f"""
        QWidget {{
            background-color: #07111f;
            color: #e9f3ff;
            font-size: {fonte_base}px;
        }}

        QLabel#TitleLabel {{
            font-size: {int(26 * self.scale)}px;
            font-weight: 800;
            color: #ffffff;
        }}

        QLabel#SubtitleLabel {{
            font-size: {int(12 * self.scale)}px;
            color: #79a7d3;
        }}

        QLabel#SectionLabel {{
            background-color: #08192f;
            border-left: 4px solid #16d9ff;
            padding: {int(6 * self.scale)}px {int(10 * self.scale)}px;
            border-radius: {int(8 * self.scale)}px;
            font-size: {int(12 * self.scale)}px;
            font-weight: 700;
            color: #d7ebff;
        }}

        QFrame#SidebarFrame {{
            background-color: #061121;
            border: 1px solid #10325c;
            border-radius: {int(22 * self.scale)}px;
        }}

        QFrame#Card {{
            background-color: #0a1b31;
            border: 1px solid #163f71;
            border-radius: {int(18 * self.scale)}px;
        }}

        QLabel#MetricTitle {{
            color: #9bc7f3;
            font-size: {int(11 * self.scale)}px;
            font-weight: 600;
        }}

        QLabel#MetricValue {{
            color: #ffffff;
            font-size: {int(20 * self.scale)}px;
            font-weight: 800;
        }}

        QLabel#FieldLabel {{
            color: #b6d7f7;
            font-size: {int(11 * self.scale)}px;
            font-weight: 700;
        }}

        QPushButton {{
            background-color: #1fa2dc;
            color: white;
            border: none;
            border-radius: {int(14 * self.scale)}px;
            padding: {int(12 * self.scale)}px;
            font-size: {int(12 * self.scale)}px;
            font-weight: 700;
        }}

        QPushButton:hover {{
            background-color: #31b7f2;
        }}

        QPushButton:pressed {{
            background-color: #1388bf;
        }}

        QPushButton#SecondaryButton {{
            background-color: #163357;
            border: 1px solid #1f5d9f;
        }}

        QPushButton#SecondaryButton:hover {{
            background-color: #1b4372;
        }}

        QPushButton#ColorButton {{
            background-color: #163357;
            border: 1px solid #235c99;
            text-align: left;
            padding-left: {int(12 * self.scale)}px;
        }}

        QSpinBox, QComboBox {{
            background-color: #0f2542;
            border: 1px solid #1d568f;
            border-radius: {int(10 * self.scale)}px;
            padding: {int(8 * self.scale)}px;
            min-height: {int(18 * self.scale)}px;
            color: white;
        }}

        QComboBox QAbstractItemView {{
            background-color: #0f2542;
            color: white;
            selection-background-color: #1fa2dc;
            border: 1px solid #1d568f;
        }}

        QCheckBox {{
            spacing: {int(8 * self.scale)}px;
        }}

        QTextEdit {{
            background-color: #08131f;
            border: 1px solid #1b3f69;
            border-radius: {int(14 * self.scale)}px;
            padding: {int(10 * self.scale)}px;
            color: #dcecff;
        }}

        QScrollArea {{
            border: none;
            background: transparent;
        }}
        """)

    def _montar_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(
            int(16 * self.scale), int(16 * self.scale),
            int(16 * self.scale), int(16 * self.scale)
        )
        root.setSpacing(int(16 * self.scale))

        self.sidebar_frame = QFrame()
        self.sidebar_frame.setObjectName("SidebarFrame")
        self.sidebar_frame.setMinimumWidth(int(400 * self.scale))
        self.sidebar_frame.setMaximumWidth(int(470 * self.scale))

        sidebar_outer = QVBoxLayout(self.sidebar_frame)
        sidebar_outer.setContentsMargins(
            int(14 * self.scale), int(14 * self.scale),
            int(14 * self.scale), int(14 * self.scale)
        )

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)

        self.sidebar_content = QWidget()
        self.sidebar_layout = QVBoxLayout(self.sidebar_content)
        self.sidebar_layout.setSpacing(int(14 * self.scale))
        self.sidebar_layout.setContentsMargins(
            int(10 * self.scale), int(10 * self.scale),
            int(10 * self.scale), int(10 * self.scale)
        )

        self.scroll.setWidget(self.sidebar_content)
        sidebar_outer.addWidget(self.scroll)

        self._montar_header()
        self._montar_card_projeto()
        self._montar_card_acoes()
        self._montar_card_estilo()
        self._montar_card_metricas()
        self._montar_card_log()

        self.sidebar_layout.addStretch()

        self.web = QWebEngineView()
        self.web.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
        self.web.settings().setAttribute(QWebEngineSettings.JavascriptEnabled, True)

        mapa_frame = QFrame()
        mapa_frame.setObjectName("Card")
        mapa_layout = QVBoxLayout(mapa_frame)
        mapa_layout.setContentsMargins(
            int(12 * self.scale), int(12 * self.scale),
            int(12 * self.scale), int(12 * self.scale)
        )
        mapa_layout.addWidget(self.web)

        root.addWidget(self.sidebar_frame, 0)
        root.addWidget(mapa_frame, 1)

    def _montar_header(self):
        card = self._criar_card()
        layout = QVBoxLayout(card)
        layout.setSpacing(int(6 * self.scale))

        logo_label = QLabel()
        logo_label.setAlignment(Qt.AlignCenter)

        logo_path = os.path.join(os.path.dirname(__file__), "logo_geoflight.png")
        if os.path.exists(logo_path):
            pix = QPixmap(logo_path)
            pix = pix.scaled(
                int(170 * self.scale),
                int(170 * self.scale),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation
            )
            logo_label.setPixmap(pix)
        else:
            logo_label.setText("✈")
            logo_label.setStyleSheet(f"font-size: {int(48 * self.scale)}px; color: #16d9ff;")

        titulo = QLabel("GeoFlight Route")
        titulo.setObjectName("TitleLabel")
        titulo.setAlignment(Qt.AlignCenter)

        subtitulo = QLabel("Planejamento, visualização e métricas da missão")
        subtitulo.setObjectName("SubtitleLabel")
        subtitulo.setAlignment(Qt.AlignCenter)

        layout.addWidget(logo_label)
        layout.addWidget(titulo)
        layout.addWidget(subtitulo)

        self.sidebar_layout.addWidget(card)

    def _montar_card_projeto(self):
        self.sidebar_layout.addWidget(self._section_label("Projeto"))

        card = self._criar_card()
        layout = QVBoxLayout(card)
        layout.setSpacing(int(8 * self.scale))

        self.lbl_pasta = QLabel("Nenhuma pasta selecionada")
        self.lbl_pasta.setWordWrap(True)
        self.lbl_pasta.setStyleSheet(f"color: #d9ebff; font-size: {int(12 * self.scale)}px; padding: 4px;")

        self.lbl_status = QLabel("Aguardando processamento")
        self.lbl_status.setStyleSheet(f"color: #79c8ff; font-size: {int(12 * self.scale)}px; font-weight: 700;")

        layout.addWidget(self.lbl_pasta)
        layout.addWidget(self.lbl_status)

        self.sidebar_layout.addWidget(card)

    def _montar_card_acoes(self):
        self.sidebar_layout.addWidget(self._section_label("Ações"))

        card = self._criar_card()
        layout = QVBoxLayout(card)
        layout.setSpacing(int(12 * self.scale))

        self.btn_pasta = QPushButton("Selecionar Pasta")
        self.btn_pasta.clicked.connect(self.escolher_pasta)

        self.btn_processar = QPushButton("Processar Missão")
        self.btn_processar.clicked.connect(self.processar)

        row1 = QHBoxLayout()
        row1.setSpacing(int(10 * self.scale))

        self.btn_kml = QPushButton("Abrir KML")
        self.btn_kml.setObjectName("SecondaryButton")
        self.btn_kml.clicked.connect(self.abrir_kml)
        self.btn_kml.setEnabled(False)

        self.btn_html = QPushButton("Abrir HTML")
        self.btn_html.setObjectName("SecondaryButton")
        self.btn_html.clicked.connect(self.abrir_html)
        self.btn_html.setEnabled(False)

        row1.addWidget(self.btn_kml)
        row1.addWidget(self.btn_html)

        self.btn_pdf = QPushButton("Abrir Relatório PDF")
        self.btn_pdf.setObjectName("SecondaryButton")
        self.btn_pdf.clicked.connect(self.abrir_pdf)
        self.btn_pdf.setEnabled(False)

        layout.addWidget(self.btn_pasta)
        layout.addWidget(self.btn_processar)
        layout.addLayout(row1)
        layout.addWidget(self.btn_pdf)

        self.sidebar_layout.addWidget(card)

    def _montar_card_estilo(self):
        self.sidebar_layout.addWidget(self._section_label("Estilo do mapa"))

        card = self._criar_card()
        layout = QVBoxLayout(card)
        layout.setSpacing(int(10 * self.scale))

        self.btn_cor_rota = self._criar_botao_cor("Cor da rota", self.cores["cor_rota"], self.escolher_cor_rota)
        self.btn_cor_pontos = self._criar_botao_cor("Cor dos pontos", self.cores["cor_pontos"], self.escolher_cor_pontos)
        self.btn_cor_poligono = self._criar_botao_cor("Cor do polígono", self.cores["cor_poligono"], self.escolher_cor_poligono)

        self.spin_raio_ponto = QSpinBox()
        self.spin_raio_ponto.setRange(2, 18)
        self.spin_raio_ponto.setValue(6)

        self.spin_espessura_rota = QSpinBox()
        self.spin_espessura_rota.setRange(1, 12)
        self.spin_espessura_rota.setValue(3)

        self.check_preencher_poligono = QCheckBox("Preencher polígono")
        self.check_preencher_poligono.setChecked(False)

        self.combo_mapa_base = QComboBox()
        self.combo_mapa_base.addItem("Satélite Esri", "esri_sat")
        self.combo_mapa_base.addItem("OpenStreetMap", "osm")
        self.combo_mapa_base.addItem("Esri Topográfico", "esri_topo")
        self.combo_mapa_base.addItem("Carto Claro", "carto_light")
        self.combo_mapa_base.addItem("Carto Escuro", "carto_dark")
        self.combo_mapa_base.addItem("OpenTopoMap", "open_topo")
        self.combo_mapa_base.setCurrentIndex(0)

        layout.addWidget(self.btn_cor_rota)
        layout.addWidget(self.btn_cor_pontos)
        layout.addWidget(self.btn_cor_poligono)

        linha1 = QHBoxLayout()
        linha1.addWidget(self._field_label("Tamanho dos pontos"))
        linha1.addWidget(self.spin_raio_ponto)
        layout.addLayout(linha1)

        linha2 = QHBoxLayout()
        linha2.addWidget(self._field_label("Espessura da rota"))
        linha2.addWidget(self.spin_espessura_rota)
        layout.addLayout(linha2)

        linha3 = QVBoxLayout()
        linha3.addWidget(self._field_label("Mapa-base inicial"))
        linha3.addWidget(self.combo_mapa_base)
        layout.addLayout(linha3)

        layout.addWidget(self.check_preencher_poligono)

        self.sidebar_layout.addWidget(card)

    def _montar_card_metricas(self):
        self.sidebar_layout.addWidget(self._section_label("Métricas da missão"))

        card = self._criar_card()
        grid = QGridLayout(card)
        grid.setHorizontalSpacing(int(10 * self.scale))
        grid.setVerticalSpacing(int(10 * self.scale))
        grid.setContentsMargins(
            int(10 * self.scale), int(10 * self.scale),
            int(10 * self.scale), int(10 * self.scale)
        )

        self.metric_cards = {
            "imagens": self._metric_card("Imagens", "--"),
            "validas": self._metric_card("Válidas", "--"),
            "altitude_media": self._metric_card("Altitude média", "--"),
            "distancia_km": self._metric_card("Distância", "--"),
            "area_ha": self._metric_card("Área estimada", "--"),
            "duracao": self._metric_card("Duração", "--"),
            "inicio": self._metric_card("Início", "--"),
            "fim": self._metric_card("Fim", "--"),
        }

        posicoes = [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1), (3, 0), (3, 1)]

        for widget, (r, c) in zip(self.metric_cards.values(), posicoes):
            grid.addWidget(widget, r, c)

        self.sidebar_layout.addWidget(card)

    def _montar_card_log(self):
        self.sidebar_layout.addWidget(self._section_label("Log do processamento"))

        card = self._criar_card()
        layout = QVBoxLayout(card)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(int(180 * self.scale))
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        rodape = QLabel("GeoFlight Suite • Relatórios automáticos por FIP")
        rodape.setStyleSheet(f"color: #77a7d3; font-size: {int(11 * self.scale)}px;")

        layout.addWidget(self.log)
        layout.addWidget(rodape)

        self.sidebar_layout.addWidget(card)

    def _metric_card(self, titulo, valor):
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumHeight(int(108 * self.scale))

        layout = QVBoxLayout(card)
        layout.setSpacing(int(4 * self.scale))
        layout.setContentsMargins(
            int(16 * self.scale), int(14 * self.scale),
            int(16 * self.scale), int(14 * self.scale)
        )

        lbl_titulo = QLabel(titulo)
        lbl_titulo.setObjectName("MetricTitle")

        lbl_valor = QLabel(valor)
        lbl_valor.setObjectName("MetricValue")
        lbl_valor.setWordWrap(True)

        layout.addWidget(lbl_titulo)
        layout.addWidget(lbl_valor)
        layout.addStretch()

        card.value_label = lbl_valor
        return card

    def _criar_card(self):
        card = QFrame()
        card.setObjectName("Card")
        return card

    def _section_label(self, texto):
        lbl = QLabel(texto)
        lbl.setObjectName("SectionLabel")
        return lbl

    def _field_label(self, texto):
        lbl = QLabel(texto)
        lbl.setObjectName("FieldLabel")
        return lbl

    def _criar_botao_cor(self, titulo, cor_inicial, slot):
        btn = QPushButton(f"{titulo}: {cor_inicial}")
        btn.setObjectName("ColorButton")
        btn.clicked.connect(slot)
        self._atualizar_visual_botao_cor(btn, cor_inicial)
        return btn

    def _atualizar_visual_botao_cor(self, botao, cor_hex):
        texto_base = botao.text().split(":")[0]
        botao.setText(f"{texto_base}: {cor_hex}")

    def _carregar_placeholder_inicial(self):
        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8"/>
            <style>
                html, body {
                    margin: 0;
                    width: 100%;
                    height: 100%;
                    overflow: hidden;
                    background: linear-gradient(135deg, #08111c, #0a2036);
                    font-family: Arial, sans-serif;
                    color: white;
                }
                .wrap {
                    height: 100%;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    text-align: center;
                    padding: 40px;
                    box-sizing: border-box;
                }
                .card {
                    border: 1px solid rgba(22, 217, 255, 0.25);
                    border-radius: 24px;
                    background: rgba(8, 21, 38, 0.70);
                    padding: 42px;
                    max-width: 720px;
                    box-shadow: 0 0 40px rgba(0,0,0,0.35);
                }
                .icon {
                    font-size: 70px;
                    color: #16d9ff;
                    margin-bottom: 12px;
                }
                h1 {
                    margin: 0 0 10px 0;
                    font-size: 36px;
                }
                p {
                    color: #b9d5f0;
                    font-size: 18px;
                    line-height: 1.6;
                }
            </style>
        </head>
        <body>
            <div class="wrap">
                <div class="card">
                    <div class="icon">✈</div>
                    <h1>GeoFlight Route</h1>
                    <p>Selecione a pasta de imagens da FIP para gerar mapa, KML e relatório PDF automaticamente na pasta 08- RELATORIO VOO.</p>
                </div>
            </div>
        </body>
        </html>
        """
        self.web.setHtml(html)

    def escolher_cor_rota(self):
        self._escolher_cor("cor_rota", self.btn_cor_rota)

    def escolher_cor_pontos(self):
        self._escolher_cor("cor_pontos", self.btn_cor_pontos)

    def escolher_cor_poligono(self):
        self._escolher_cor("cor_poligono", self.btn_cor_poligono)

    def _escolher_cor(self, chave, botao):
        cor = QColorDialog.getColor(QColor(self.cores[chave]), self, "Escolher cor")
        if cor.isValid():
            self.cores[chave] = cor.name()
            self._atualizar_visual_botao_cor(botao, cor.name())

    def obter_estilo(self):
        return {
            "cor_rota": self.cores["cor_rota"],
            "cor_pontos": self.cores["cor_pontos"],
            "cor_poligono": self.cores["cor_poligono"],
            "raio_ponto": self.spin_raio_ponto.value(),
            "espessura_rota": self.spin_espessura_rota.value(),
            "preencher_poligono": self.check_preencher_poligono.isChecked(),
            "opacidade_preenchimento": 0.18,
            "mapa_base": self.combo_mapa_base.currentData(),
        }

    def log_msg(self, msg):
        self.log.append(msg)

    def escolher_pasta(self):
        pasta = QFileDialog.getExistingDirectory(self, "Selecionar Pasta")
        if pasta:
            self.pasta = pasta
            self.lbl_pasta.setText(pasta)
            self.lbl_status.setText("Pasta selecionada")
            self.log_msg(f"📂 Pasta selecionada: {pasta}")

    def processar(self):
        if not self.pasta:
            QMessageBox.warning(self, "Atenção", "Selecione uma pasta primeiro.")
            return

        self.lbl_status.setText("Processando missão...")
        self.btn_processar.setEnabled(False)
        self.btn_kml.setEnabled(False)
        self.btn_html.setEnabled(False)
        self.btn_pdf.setEnabled(False)

        estilo = self.obter_estilo()

        self.log_msg("🚀 Iniciando processamento...")
        self.log_msg(f"🗺️ Mapa-base inicial: {self.combo_mapa_base.currentText()}")
        self.log_msg("📄 Relatório PDF será gerado automaticamente")

        self.worker = Worker(self.pasta, estilo)
        self.worker.finished.connect(self.finalizado)
        self.worker.error.connect(self.erro)
        self.worker.start()

    def finalizado(self, kml, html, pdf, metricas):
        self.kml_path = normalizar_caminho(kml)
        self.html_path = normalizar_caminho(html)
        self.pdf_path = normalizar_caminho(pdf)

        self.lbl_status.setText("Missão processada com sucesso")
        self.btn_processar.setEnabled(True)
        self.btn_kml.setEnabled(True)
        self.btn_html.setEnabled(True)
        self.btn_pdf.setEnabled(True)

        self.log_msg("✅ Processamento concluído")
        self.log_msg(f"📍 KML: {self.kml_path}")
        self.log_msg(f"🌍 HTML: {self.html_path}")
        self.log_msg(f"📄 PDF: {self.pdf_path}")

        pasta_saida = metricas.get("pasta_saida")
        if pasta_saida:
            self.log_msg(f"📁 Saída enviada para: {pasta_saida}")

        self._atualizar_metricas(metricas)

        if self.html_path and os.path.exists(self.html_path):
            self.web.load(QUrl.fromLocalFile(self.html_path))

    def erro(self, msg):
        self.lbl_status.setText("Erro no processamento")
        self.btn_processar.setEnabled(True)
        self.log_msg(f"❌ {msg}")
        QMessageBox.critical(self, "Erro", msg)

    def _abrir_arquivo_com_feedback(self, caminho, tipo):
        caminho = normalizar_caminho(caminho)

        if not caminho:
            QMessageBox.warning(self, "Atenção", f"Nenhum arquivo de {tipo} foi gerado ainda.")
            return

        if not os.path.exists(caminho):
            self.log_msg(f"❌ {tipo}: arquivo não encontrado em {caminho}")
            QMessageBox.warning(self, "Arquivo não encontrado", f"O arquivo de {tipo} não foi encontrado:\n{caminho}")
            return

        self.log_msg(f"📂 Tentando abrir {tipo}: {caminho}")
        ok, erro = abrir_arquivo_sistema(caminho)
        if ok:
            self.log_msg(f"✅ Comando de abertura enviado para {tipo}")
        else:
            self.log_msg(f"❌ Falha ao abrir {tipo}: {erro}")
            QMessageBox.critical(self, f"Erro ao abrir {tipo}", erro)

    def abrir_kml(self):
        self._abrir_arquivo_com_feedback(self.kml_path, "KML")

    def abrir_html(self):
        self._abrir_arquivo_com_feedback(self.html_path, "HTML")

    def abrir_pdf(self):
        self._abrir_arquivo_com_feedback(self.pdf_path, "PDF")

    def _atualizar_metricas(self, m):
        self.metric_cards["imagens"].value_label.setText(str(m.get("total_imagens", "--")))
        self.metric_cards["validas"].value_label.setText(f'{m.get("validas", "--")} / {m.get("total_imagens", "--")}')
        self.metric_cards["altitude_media"].value_label.setText(f'{fmt_num(m.get("altitude_media"), 1)} m')
        self.metric_cards["distancia_km"].value_label.setText(f'{fmt_num(m.get("distancia_km"), 2)} km')
        self.metric_cards["area_ha"].value_label.setText(f'{fmt_num(m.get("area_ha"), 2)} ha')
        self.metric_cards["duracao"].value_label.setText(m.get("duracao", "--"))
        self.metric_cards["inicio"].value_label.setText(m.get("inicio", "--"))
        self.metric_cards["fim"].value_label.setText(m.get("fim", "--"))


if __name__ == "__main__":
    os.environ["QTWEBENGINE_DISABLE_GPU"] = "1"

    try:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    except Exception:
        pass

    app = QApplication(sys.argv)
    janela = App()
    janela.show()
    sys.exit(app.exec())
