import json
import math
import os
import re
from datetime import datetime

import exifread
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import unary_union

from PIL import Image, ImageDraw, ImageFont

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas
    REPORTLAB_OK = True
except Exception:
    REPORTLAB_OK = False


FOCAL_LENGTH = 8.8
SENSOR_WIDTH = 13.2
SENSOR_HEIGHT = 8.8


# =========================
# EXIF E GEOMETRIA
# =========================

def dms_para_decimal(dms, ref):
    graus = float(dms.values[0].num) / float(dms.values[0].den)
    minutos = float(dms.values[1].num) / float(dms.values[1].den)
    segundos = float(dms.values[2].num) / float(dms.values[2].den)

    decimal = graus + (minutos / 60.0) + (segundos / 3600.0)
    if ref in ["S", "W"]:
        decimal = -decimal
    return decimal


def extrair_dados(caminho):
    with open(caminho, "rb") as f:
        tags = exifread.process_file(f, details=False)

    try:
        lat = dms_para_decimal(tags["GPS GPSLatitude"], tags["GPS GPSLatitudeRef"].values)
        lon = dms_para_decimal(tags["GPS GPSLongitude"], tags["GPS GPSLongitudeRef"].values)
        alt = float(tags["GPS GPSAltitude"].values[0].num) / float(tags["GPS GPSAltitude"].values[0].den)
        data = datetime.strptime(str(tags["EXIF DateTimeOriginal"]), "%Y:%m:%d %H:%M:%S")
        return lat, lon, alt, data
    except Exception:
        return None


def calcular_footprint(lat, lon, altitude):
    largura = (altitude * SENSOR_WIDTH) / FOCAL_LENGTH
    altura = (altitude * SENSOR_HEIGHT) / FOCAL_LENGTH

    dy = altura / 110540
    dx = largura / (111320 * max(0.000001, math.cos(math.radians(lat))))

    return Polygon([
        (lon - dx / 2, lat - dy / 2),
        (lon + dx / 2, lat - dy / 2),
        (lon + dx / 2, lat + dy / 2),
        (lon - dx / 2, lat + dy / 2),
    ])


# =========================
# ESTRUTURA DE PASTAS / FIP
# =========================

def obter_info_fip(pasta_imagens):
    """
    Exemplo esperado:
    /home/.../FIP - 446/04 - FOTO AERO GEOLOCALIZADA/

    Saída:
    - numero_fip: 446
    - pasta_fip: /home/.../FIP - 446
    - pasta_saida: /home/.../FIP - 446/08- RELATORIO VOO
    """
    pasta_imagens = os.path.abspath(pasta_imagens)
    pasta_fip = os.path.dirname(pasta_imagens)
    nome_pasta_fip = os.path.basename(pasta_fip)

    match = re.search(r"FIP\s*-\s*(\d+)", nome_pasta_fip, flags=re.IGNORECASE)
    numero_fip = match.group(1) if match else "SEM_NUMERO"

    pasta_saida = os.path.join(pasta_fip, "08- RELATORIO VOO")
    os.makedirs(pasta_saida, exist_ok=True)

    return {
        "numero_fip": numero_fip,
        "nome_fip": f"FIP - {numero_fip}",
        "pasta_fip": pasta_fip,
        "pasta_saida": pasta_saida,
    }


# =========================
# MÉTRICAS
# =========================

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


def calcular_distancia_total(pontos):
    total = 0.0
    for i in range(len(pontos) - 1):
        p1 = pontos[i]
        p2 = pontos[i + 1]
        total += haversine_m(p1["lat"], p1["lon"], p2["lat"], p2["lon"])
    return total


def area_aproximada_m2(geom):
    if geom.is_empty:
        return 0.0

    def polygon_area_m2(poly):
        coords = list(poly.exterior.coords)
        if len(coords) < 3:
            return 0.0

        centro = poly.centroid
        lat0 = math.radians(centro.y)
        lon0 = centro.x
        lat_base = centro.y

        metros = []
        for lon, lat in coords:
            x = (lon - lon0) * 111320 * math.cos(lat0)
            y = (lat - lat_base) * 110540
            metros.append((x, y))

        area = 0.0
        for i in range(len(metros) - 1):
            x1, y1 = metros[i]
            x2, y2 = metros[i + 1]
            area += (x1 * y2) - (x2 * y1)

        return abs(area) / 2.0

    if geom.geom_type == "Polygon":
        return polygon_area_m2(geom)

    if geom.geom_type == "MultiPolygon":
        return sum(polygon_area_m2(poly) for poly in geom.geoms)

    return 0.0


def formatar_duracao(delta):
    total_segundos = int(delta.total_seconds())
    horas = total_segundos // 3600
    minutos = (total_segundos % 3600) // 60
    segundos = total_segundos % 60

    if horas > 0:
        return f"{horas}h {minutos}m {segundos}s"
    if minutos > 0:
        return f"{minutos}m {segundos}s"
    return f"{segundos}s"


# =========================
# EXPORTAÇÃO KML / HTML
# =========================

def hex_para_kml(cor_hex, alpha="ff"):
    cor_hex = cor_hex.lstrip("#")
    if len(cor_hex) != 6:
        return "ff0000ff"

    rr = cor_hex[0:2]
    gg = cor_hex[2:4]
    bb = cor_hex[4:6]
    return f"{alpha}{bb}{gg}{rr}"


def gerar_kml(caminho_saida, linha, poligono, estilo):
    coords_linha = list(linha.coords)

    cor_rota_kml = hex_para_kml(estilo["cor_rota"])
    cor_poligono_kml = hex_para_kml(estilo["cor_poligono"])

    def formatar(coords):
        return " ".join([f"{x},{y},0" for x, y in coords])

    partes_poligono = []

    if poligono.geom_type == "Polygon":
        partes_poligono.append(f"""
<Placemark>
    <name>Área de Cobertura</name>
    <Style>
        <LineStyle>
            <color>{cor_poligono_kml}</color>
            <width>2</width>
        </LineStyle>
        <PolyStyle>
            <fill>0</fill>
        </PolyStyle>
    </Style>
    <Polygon>
        <outerBoundaryIs>
            <LinearRing>
                <coordinates>
                    {formatar(list(poligono.exterior.coords))}
                </coordinates>
            </LinearRing>
        </outerBoundaryIs>
    </Polygon>
</Placemark>
""")
    elif poligono.geom_type == "MultiPolygon":
        for i, poly in enumerate(poligono.geoms, start=1):
            partes_poligono.append(f"""
<Placemark>
    <name>Área de Cobertura {i}</name>
    <Style>
        <LineStyle>
            <color>{cor_poligono_kml}</color>
            <width>2</width>
        </LineStyle>
        <PolyStyle>
            <fill>0</fill>
        </PolyStyle>
    </Style>
    <Polygon>
        <outerBoundaryIs>
            <LinearRing>
                <coordinates>
                    {formatar(list(poly.exterior.coords))}
                </coordinates>
            </LinearRing>
        </outerBoundaryIs>
    </Polygon>
</Placemark>
""")

    kml = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
<Document>

<Placemark>
    <name>Rota de Voo</name>
    <Style>
        <LineStyle>
            <color>{cor_rota_kml}</color>
            <width>{estilo["espessura_rota"]}</width>
        </LineStyle>
    </Style>
    <LineString>
        <coordinates>
            {formatar(coords_linha)}
        </coordinates>
    </LineString>
</Placemark>

{''.join(partes_poligono)}

</Document>
</kml>
"""

    with open(caminho_saida, "w", encoding="utf-8") as f:
        f.write(kml)

    return caminho_saida


def gerar_html(caminho_saida, linha, poligono, pontos, estilo):
    centro = linha.centroid.coords[0]

    rota_geojson = mapping(linha)
    poligono_geojson = mapping(poligono)

    pontos_features = []
    for p in pontos:
        pontos_features.append({
            "type": "Feature",
            "geometry": mapping(Point(p["lon"], p["lat"])),
            "properties": {
                "arquivo": p["arquivo"],
                "data": p["data"].strftime("%d/%m/%Y %H:%M:%S"),
                "altitude": round(p["alt"], 2),
            }
        })

    pontos_geojson = {
        "type": "FeatureCollection",
        "features": pontos_features
    }

    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<title>GeoFlight Preview</title>

<link rel="stylesheet" href="https://unpkg.com/leaflet/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet/dist/leaflet.js"></script>

<style>
html, body {{
    margin: 0;
    height: 100%;
    background: #07111f;
}}
#map {{
    height: 100%;
    width: 100%;
}}
.leaflet-popup-content-wrapper {{
    background: #0a1b31;
    color: #e8f3ff;
    border: 1px solid #184b7f;
}}
.leaflet-popup-tip {{
    background: #0a1b31;
}}
.leaflet-control-layers {{
    background: rgba(10, 27, 49, 0.95);
    color: #ffffff;
    border: 1px solid #184b7f;
}}
.leaflet-control-layers label {{
    color: #ffffff;
}}
</style>
</head>

<body>
<div id="map"></div>

<script>
var estilo = {json.dumps(estilo)};
var rotaGeoJSON = {json.dumps(rota_geojson)};
var poligonoGeoJSON = {json.dumps(poligono_geojson)};
var pontosGeoJSON = {json.dumps(pontos_geojson)};

var map = L.map('map').setView([{centro[1]}, {centro[0]}], 16);

// BASEMAPS
var osm = L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap'
}});

var esriSat = L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}',
    {{
        maxZoom: 19,
        attribution: 'Tiles &copy; Esri'
    }}
);

var esriTopo = L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{{z}}/{{y}}/{{x}}',
    {{
        maxZoom: 19,
        attribution: 'Tiles &copy; Esri'
    }}
);

var cartoLight = L.tileLayer(
    'https://{{s}}.basemaps.cartocdn.com/light_all/{{z}}/{{x}}/{{y}}{{r}}.png',
    {{
        maxZoom: 20,
        attribution: '&copy; OpenStreetMap &copy; CARTO',
        subdomains: 'abcd'
    }}
);

var cartoDark = L.tileLayer(
    'https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png',
    {{
        maxZoom: 20,
        attribution: '&copy; OpenStreetMap &copy; CARTO',
        subdomains: 'abcd'
    }}
);

var openTopo = L.tileLayer(
    'https://{{s}}.tile.opentopomap.org/{{z}}/{{x}}/{{y}}.png',
    {{
        maxZoom: 17,
        attribution: '&copy; OpenStreetMap contributors, SRTM | OpenTopoMap',
        subdomains: 'abc'
    }}
);

var mapaPadrao = estilo.mapa_base || "esri_sat";

var mapasBasePorId = {{
    "esri_sat": esriSat,
    "osm": osm,
    "esri_topo": esriTopo,
    "carto_light": cartoLight,
    "carto_dark": cartoDark,
    "open_topo": openTopo
}};

(mapasBasePorId[mapaPadrao] || esriSat).addTo(map);

// CAMADAS DO PROJETO
var camadaRota = L.geoJSON(rotaGeoJSON, {{
    style: function() {{
        return {{
            color: estilo.cor_rota,
            weight: estilo.espessura_rota
        }};
    }}
}});

var camadaPoligono = L.geoJSON(poligonoGeoJSON, {{
    style: function() {{
        return {{
            color: estilo.cor_poligono,
            weight: 2,
            fill: estilo.preencher_poligono,
            fillColor: estilo.cor_poligono,
            fillOpacity: estilo.opacidade_preenchimento
        }};
    }}
}});

var camadaPontos = L.geoJSON(pontosGeoJSON, {{
    pointToLayer: function(feature, latlng) {{
        return L.circleMarker(latlng, {{
            radius: estilo.raio_ponto,
            color: estilo.cor_pontos,
            fillColor: estilo.cor_pontos,
            fillOpacity: 0.9,
            weight: 2
        }});
    }},
    onEachFeature: function(feature, layer) {{
        var p = feature.properties;
        layer.bindPopup(
            "<b>" + p.arquivo + "</b><br>" +
            "Data: " + p.data + "<br>" +
            "Altitude: " + p.altitude + " m"
        );
    }}
}});

camadaPoligono.addTo(map);
camadaRota.addTo(map);
camadaPontos.addTo(map);

var basemaps = {{
    "Satélite Esri": esriSat,
    "OpenStreetMap": osm,
    "Esri Topográfico": esriTopo,
    "Carto Claro": cartoLight,
    "Carto Escuro": cartoDark,
    "OpenTopoMap": openTopo
}};

var overlays = {{
    "Polígono de Cobertura": camadaPoligono,
    "Rota de Voo": camadaRota,
    "Pontos das Fotos": camadaPontos
}};

L.control.layers(basemaps, overlays, {{
    collapsed: false
}}).addTo(map);

var grupo = L.featureGroup([camadaRota, camadaPoligono, camadaPontos]);
map.fitBounds(grupo.getBounds(), {{ padding: [20, 20] }});
</script>
</body>
</html>
"""

    with open(caminho_saida, "w", encoding="utf-8") as f:
        f.write(html)

    return caminho_saida


# =========================
# PREVIEW PNG
# =========================

def _carregar_fonte(nome="DejaVuSans.ttf", tamanho=20):
    try:
        return ImageFont.truetype(nome, tamanho)
    except Exception:
        return ImageFont.load_default()


def _normalizar_xy(x, y, minx, miny, maxx, maxy, largura, altura, margem):
    dx = maxx - minx
    dy = maxy - miny

    if dx == 0:
        dx = 1e-9
    if dy == 0:
        dy = 1e-9

    area_larg = largura - 2 * margem
    area_alt = altura - 2 * margem

    escala = min(area_larg / dx, area_alt / dy)

    nx = margem + (x - minx) * escala
    ny = altura - margem - (y - miny) * escala
    return nx, ny


def gerar_preview_png(caminho_saida, linha, poligono, pontos, metricas, info_fip, estilo):
    largura = 1600
    altura = 1000
    margem = 70

    img = Image.new("RGB", (largura, altura), "#07111f")
    draw = ImageDraw.Draw(img)

    fonte_titulo = _carregar_fonte("DejaVuSans-Bold.ttf", 42)
    fonte_sub = _carregar_fonte("DejaVuSans.ttf", 24)
    fonte_texto = _carregar_fonte("DejaVuSans.ttf", 22)
    fonte_small = _carregar_fonte("DejaVuSans.ttf", 18)

    draw.rounded_rectangle((30, 30, largura - 30, altura - 30), radius=28, outline="#184b7f", width=2, fill="#0a1b31")

    draw.text((70, 60), f"GeoFlight Route • {info_fip['nome_fip']}", fill="#ffffff", font=fonte_titulo)
    draw.text((70, 118), "Preview do pós-processamento", fill="#79a7d3", font=fonte_sub)

    # painel esquerdo com métricas
    painel_x1, painel_y1, painel_x2, painel_y2 = 60, 180, 520, 920
    draw.rounded_rectangle((painel_x1, painel_y1, painel_x2, painel_y2), radius=22, outline="#235c99", width=2, fill="#08131f")

    linhas_metricas = [
        f"Total de imagens: {metricas.get('total_imagens', '--')}",
        f"Imagens válidas: {metricas.get('validas', '--')}",
        f"Imagens inválidas: {metricas.get('invalidas', '--')}",
        f"Início: {metricas.get('inicio', '--')}",
        f"Fim: {metricas.get('fim', '--')}",
        f"Duração: {metricas.get('duracao', '--')}",
        f"Altitude média: {metricas.get('altitude_media', 0):.2f} m",
        f"Distância: {metricas.get('distancia_km', 0):.3f} km",
        f"Área estimada: {metricas.get('area_ha', 0):.3f} ha",
    ]

    draw.text((90, 215), "Métricas da missão", fill="#16d9ff", font=fonte_sub)
    y = 280
    for linha_txt in linhas_metricas:
        draw.text((90, y), f"• {linha_txt}", fill="#e8f3ff", font=fonte_texto)
        y += 60

    # área do desenho
    mapa_x1, mapa_y1, mapa_x2, mapa_y2 = 560, 180, 1540, 920
    draw.rounded_rectangle((mapa_x1, mapa_y1, mapa_x2, mapa_y2), radius=22, outline="#235c99", width=2, fill="#08131f")
    draw.text((590, 215), "Resultado cartográfico", fill="#16d9ff", font=fonte_sub)

    inner_margin = 45
    draw_area_x1 = mapa_x1 + inner_margin
    draw_area_y1 = mapa_y1 + 70
    draw_area_x2 = mapa_x2 - inner_margin
    draw_area_y2 = mapa_y2 - inner_margin

    # bounds combinados
    geoms = [linha]
    if poligono and not poligono.is_empty:
        geoms.append(poligono)

    minx = min(g.bounds[0] for g in geoms)
    miny = min(g.bounds[1] for g in geoms)
    maxx = max(g.bounds[2] for g in geoms)
    maxy = max(g.bounds[3] for g in geoms)

    area_w = draw_area_x2 - draw_area_x1
    area_h = draw_area_y2 - draw_area_y1

    def nxy(x, y):
        nx, ny = _normalizar_xy(x, y, minx, miny, maxx, maxy, area_w, area_h, 20)
        return draw_area_x1 + nx, draw_area_y1 + ny

    # grid leve
    for i in range(6):
        xx = draw_area_x1 + (area_w / 5) * i
        yy = draw_area_y1 + (area_h / 5) * i
        draw.line((xx, draw_area_y1, xx, draw_area_y2), fill="#10243e", width=1)
        draw.line((draw_area_x1, yy, draw_area_x2, yy), fill="#10243e", width=1)

    # polígono
    cor_pol = estilo.get("cor_poligono", "#16d9ff")
    cor_rota = estilo.get("cor_rota", "#16d9ff")
    cor_pts = estilo.get("cor_pontos", "#ffb300")

    if poligono.geom_type == "Polygon":
        coords = [nxy(x, y) for x, y in poligono.exterior.coords]
        draw.line(coords, fill=cor_pol, width=3)
    elif poligono.geom_type == "MultiPolygon":
        for poly in poligono.geoms:
            coords = [nxy(x, y) for x, y in poly.exterior.coords]
            draw.line(coords, fill=cor_pol, width=3)

    # rota
    coords_linha = [nxy(x, y) for x, y in linha.coords]
    if len(coords_linha) >= 2:
        draw.line(coords_linha, fill=cor_rota, width=max(2, estilo.get("espessura_rota", 3)))

    # pontos
    raio = max(3, estilo.get("raio_ponto", 6))
    for idx, p in enumerate(pontos):
        px, py = nxy(p["lon"], p["lat"])
        draw.ellipse((px - raio, py - raio, px + raio, py + raio), fill=cor_pts, outline="#ffffff", width=1)

        if idx == 0:
            draw.text((px + 10, py - 10), "Início", fill="#ffffff", font=fonte_small)
        elif idx == len(pontos) - 1:
            draw.text((px + 10, py - 10), "Fim", fill="#ffffff", font=fonte_small)

    draw.text((590, 885), f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}", fill="#79a7d3", font=fonte_small)

    img.save(caminho_saida)
    return caminho_saida


# =========================
# PDF
# =========================

def gerar_pdf_relatorio(caminho_saida, info_fip, pasta_imagens, metricas, estilo, caminhos_saida):
    if not REPORTLAB_OK:
        raise RuntimeError(
            "Biblioteca 'reportlab' não encontrada. Instale com: pip install reportlab"
        )

    c = canvas.Canvas(caminho_saida, pagesize=A4)
    largura, altura = A4

    x = 2 * cm
    y = altura - 2 * cm

    c.setFillColorRGB(0.04, 0.10, 0.19)
    c.rect(0, 0, largura, altura, stroke=0, fill=1)

    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(x, y, f"GeoFlight Route - Relatório de Voo ({info_fip['nome_fip']})")

    y -= 0.8 * cm
    c.setFont("Helvetica", 10)
    c.setFillColorRGB(0.74, 0.86, 0.96)
    c.drawString(x, y, f"Data do processamento: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")

    y -= 0.7 * cm
    c.drawString(x, y, f"Pasta de imagens: {pasta_imagens}")

    y -= 0.5 * cm
    c.drawString(x, y, f"Pasta de saída: {info_fip['pasta_saida']}")

    # bloco de métricas
    y -= 1.0 * cm
    c.setFillColorRGB(0.09, 0.36, 0.60)
    c.roundRect(x - 0.2 * cm, y - 5.4 * cm, 17 * cm, 5.6 * cm, 8, stroke=0, fill=1)

    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(x, y - 0.4 * cm, "Métricas da missão")

    c.setFont("Helvetica", 10)
    linhas = [
        f"Total de imagens: {metricas.get('total_imagens', '--')}",
        f"Imagens válidas: {metricas.get('validas', '--')}",
        f"Imagens inválidas: {metricas.get('invalidas', '--')}",
        f"Início da captura: {metricas.get('inicio', '--')}",
        f"Fim da captura: {metricas.get('fim', '--')}",
        f"Duração: {metricas.get('duracao', '--')}",
        f"Altitude média: {metricas.get('altitude_media', 0):.2f} m",
        f"Distância da rota: {metricas.get('distancia_km', 0):.3f} km",
        f"Área estimada: {metricas.get('area_ha', 0):.3f} ha",
    ]

    y_text = y - 1.2 * cm
    for item in linhas:
        c.drawString(x + 0.2 * cm, y_text, f"• {item}")
        y_text -= 0.48 * cm

    # preview
    y_img_top = y - 6.5 * cm
    c.setFont("Helvetica-Bold", 13)
    c.setFillColorRGB(1, 1, 1)
    c.drawString(x, y_img_top, "Preview do resultado")

    preview_path = caminhos_saida.get("preview")
    if preview_path and os.path.exists(preview_path):
        c.drawImage(preview_path, x, y_img_top - 10.5 * cm, width=16.5 * cm, height=10 * cm, preserveAspectRatio=True, mask='auto')

    # arquivos gerados
    y2 = 4.0 * cm
    c.setFont("Helvetica-Bold", 12)
    c.setFillColorRGB(1, 1, 1)
    c.drawString(x, y2, "Arquivos gerados")

    c.setFont("Helvetica", 9)
    c.setFillColorRGB(0.84, 0.92, 1.0)

    arquivos_txt = [
        f"KML: {caminhos_saida.get('kml', '--')}",
        f"HTML: {caminhos_saida.get('html', '--')}",
        f"Preview PNG: {caminhos_saida.get('preview', '--')}",
        f"PDF: {caminhos_saida.get('pdf', '--')}",
    ]

    yy = y2 - 0.6 * cm
    for item in arquivos_txt:
        c.drawString(x, yy, item[:140])
        yy -= 0.42 * cm

    c.save()
    return caminho_saida


# =========================
# PROCESSAMENTO PRINCIPAL
# =========================

def processar(pasta, estilo=None):
    if estilo is None:
        estilo = {
            "cor_rota": "#16d9ff",
            "cor_pontos": "#ffb300",
            "cor_poligono": "#16d9ff",
            "raio_ponto": 6,
            "espessura_rota": 3,
            "preencher_poligono": False,
            "opacidade_preenchimento": 0.18,
            "mapa_base": "esri_sat",
        }

    pontos = []
    footprints = []

    if not os.path.isdir(pasta):
        raise Exception("A pasta selecionada não existe.")

    arquivos = [
        f for f in os.listdir(pasta)
        if f.lower().endswith((".jpg", ".jpeg"))
    ]

    if not arquivos:
        raise Exception("Nenhuma imagem JPG/JPEG encontrada.")

    total_imagens = len(arquivos)

    for arquivo in arquivos:
        caminho_arquivo = os.path.join(pasta, arquivo)
        dados = extrair_dados(caminho_arquivo)

        if dados:
            lat, lon, alt, data = dados
            pontos.append({
                "arquivo": arquivo,
                "lat": lat,
                "lon": lon,
                "alt": alt,
                "data": data,
            })
            footprints.append(calcular_footprint(lat, lon, alt))

    validas = len(pontos)
    invalidas = total_imagens - validas

    if len(pontos) < 2:
        raise Exception("Poucos pontos válidos para gerar a rota.")

    if not footprints:
        raise Exception("Não foi possível gerar footprints válidos.")

    pontos.sort(key=lambda x: x["data"])

    coords = [(p["lon"], p["lat"]) for p in pontos]
    linha = LineString(coords)
    poligono = unary_union(footprints)

    altitudes = [p["alt"] for p in pontos]
    altitude_media = sum(altitudes) / len(altitudes)

    distancia_m = calcular_distancia_total(pontos)
    area_m2 = area_aproximada_m2(poligono)

    inicio = pontos[0]["data"]
    fim = pontos[-1]["data"]
    duracao = fim - inicio

    info_fip = obter_info_fip(pasta)
    pasta_saida = info_fip["pasta_saida"]
    numero_fip = info_fip["numero_fip"]

    nome_kml = f"Rota_voo_FIP - {numero_fip}.kml"
    nome_html = f"Mapa_voo_FIP - {numero_fip}.html"
    nome_pdf = f"Relatorio_voo_FIP - {numero_fip}.pdf"
    nome_preview = f"Preview_voo_FIP - {numero_fip}.png"

    caminho_kml = os.path.join(pasta_saida, nome_kml)
    caminho_html = os.path.join(pasta_saida, nome_html)
    caminho_pdf = os.path.join(pasta_saida, nome_pdf)
    caminho_preview = os.path.join(pasta_saida, nome_preview)

    metricas = {
        "total_imagens": total_imagens,
        "validas": validas,
        "invalidas": invalidas,
        "altitude_media": altitude_media,
        "distancia_km": distancia_m / 1000.0,
        "area_ha": area_m2 / 10000.0,
        "duracao": formatar_duracao(duracao),
        "inicio": inicio.strftime("%d/%m/%Y %H:%M:%S"),
        "fim": fim.strftime("%d/%m/%Y %H:%M:%S"),
        "fip": numero_fip,
        "pasta_saida": pasta_saida,
    }

    gerar_kml(caminho_kml, linha, poligono, estilo)
    gerar_html(caminho_html, linha, poligono, pontos, estilo)
    gerar_preview_png(caminho_preview, linha, poligono, pontos, metricas, info_fip, estilo)

    caminhos_saida = {
        "kml": caminho_kml,
        "html": caminho_html,
        "preview": caminho_preview,
        "pdf": caminho_pdf,
    }

    gerar_pdf_relatorio(caminho_pdf, info_fip, pasta, metricas, estilo, caminhos_saida)

    return caminho_kml, caminho_html, caminho_pdf, metricas
