"""Erzeugt das große Testprojekt "Grundschule Am Weinberg" in data/grundschule/.

Alles ist frei erfunden (Orte, Firmen, Personen, Maße). Aufbau und Detailgrad orientieren sich an
öffentlichen Ausschreibungen für Schulneubauten: LV mit Kurztext, Langtext und Menge, verknüpfter
Terminplan, Raumbuch, fortgeschriebene Protokolle. Mit Absicht enthalten: vier Widersprüche
(siehe docs/testprojekt-grundschule.md), überholte Termine und erledigte Punkte.

Aufruf: uv run --with reportlab --with openpyxl python scripts/build_grundschule.py
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

OUT = Path(__file__).resolve().parents[1] / "data" / "grundschule"
PROJECT = "26-014 Neubau Grundschule Am Weinberg mit Mensa (frei erfunden)"


# ------------------------------------------------------------------ PDF-Hilfen
class Pdf:
    """Schlichter Zeilensetzer mit Kopf- und Fußzeile, wie in Ausschreibungsunterlagen üblich."""

    def __init__(self, name: str, title: str, stand: str) -> None:
        self.c = Canvas(str(OUT / name), pagesize=A4, invariant=1)
        self.c.setTitle(title)
        self.title, self.stand, self.page = title, stand, 0
        self._new_page()

    def _new_page(self) -> None:
        if self.page:
            self.c.showPage()
        self.page += 1
        self.c.setFont("Helvetica", 8)
        self.c.drawString(20 * mm, 285 * mm, f"Projekt: {PROJECT}")
        self.c.drawRightString(192 * mm, 285 * mm, self.stand)
        self.c.drawString(20 * mm, 281 * mm, self.title)
        self.c.drawRightString(192 * mm, 281 * mm, f"Seite {self.page}")
        self.c.line(20 * mm, 279 * mm, 192 * mm, 279 * mm)
        self.y = 272 * mm

    def need(self, height: float) -> None:
        if self.y - height < 18 * mm:
            self._new_page()

    def row(
        self, cells: list[tuple[float, str]], bold: bool = False, size: float = 9, gap: float = 4.4
    ) -> None:
        self.need(gap * mm)
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        for x, text in cells:
            self.c.drawString(x * mm, self.y, text)
        self.y -= gap * mm

    def space(self, h: float = 3) -> None:
        self.y -= h * mm

    def wrap(self, text: str, width: float, bold: bool = False, size: float = 9) -> list[str]:
        font, lines, buf = "Helvetica-Bold" if bold else "Helvetica", [], ""
        for word in text.split():
            trial = f"{buf} {word}".strip()
            if self.c.stringWidth(trial, font, size) > width * mm and buf:
                lines.append(buf)
                buf = word
            else:
                buf = trial
        return lines + [buf]

    def paragraph(self, text: str, x: float = 20, width: float = 170, **kw) -> None:
        for line in self.wrap(text, width, **{k: v for k, v in kw.items() if k in {"bold", "size"}}):
            self.row([(x, line)], **kw)

    def save(self) -> None:
        self.c.save()


# ------------------------------------------------------------------ Leistungsverzeichnis Los 3
STANDARD = {
    "beton": "Beton liefern, einbauen und verdichten. Nachbehandlung nach DIN EN 13670 mindestens 7 Tage. "
    "Betonwarzen und Grate abschleifen. Bewehrung in gesonderter Position.",
    "schal": "Schalung liefern, herstellen, nach Gebrauch abbauen und entfernen. Schalmaterial nach Wahl des AN, "
    "Schalungsanker nach Brand- und Schallschutzanforderung schließen.",
    "erde": "Leistung einschließlich Laden, Fördern und Nebenarbeiten. Abrechnung nach Aufmaß im verdichteten Zustand. "
    "Verdichtungsnachweis durch Lastplattendruckversuch, Kosten trägt der AN.",
    "rohr": "Rohre in vorhandenem Graben auf Sandbett verlegen, einschließlich Form- und Dichtstücke, "
    "Gefälle mindestens 1,0 %. Dichtheitsprüfung nach DIN EN 1610 in gesonderter Position.",
    "mauer": "Mauerwerk im Dünnbettverfahren herstellen, Stoßfugen vermörtelt, einschließlich Kimmschicht "
    "und Anschluss an angrenzende Bauteile mit Edelstahlankern.",
    "abd": "Untergrund reinigen und vorbehandeln. Ausführung nach DIN 18533, Anschlüsse und Durchdringungen "
    "sind einzurechnen. Schutz bis zum Verfüllen ist Sache des AN.",
    "be": "Einrichten, Vorhalten für die gesamte Bauzeit und Räumen nach Abschluss der Arbeiten. "
    "Standort nach Baustelleneinrichtungsplan in Abstimmung mit der Bauleitung.",
    "stahl": "Betonstahl liefern, schneiden, biegen und nach Bewehrungsplan verlegen, einschließlich "
    "Abstandhalter, Rödeldraht und Unterstützungskörben. Abrechnung nach Stahlliste.",
    "std": "Ausführung nur auf schriftliche Anordnung der Bauleitung. Stundenlohnzettel sind täglich vorzulegen.",
}

LV = [
    ("1", "Baustelleneinrichtung", "be", [
        ("Baustelle einrichten und räumen", "1,00", "psch", ""),
        ("Bauzaun h = 2,00 m, mit Sichtschutz zur Schule", "310,00", "m", "Zwei Tore 6,00 m breit, abschließbar."),
        ("Turmdrehkran, Ausladung 45 m", "11,00", "Mt", "Traglast an der Spitze mindestens 1,6 t."),
        ("Bauleitungscontainer 6,00 x 2,50 m", "2,00", "St", "Beheizt, mit Besprechungstisch für 10 Personen."),
        ("Sanitärcontainer", "2,00", "St", ""),
        ("Bauwasseranschluss", "1,00", "psch", "Anschluss am Hydranten Weinbergstraße."),
        ("Baustromverteiler 63 A", "3,00", "St", "Prüfung nach DGUV Vorschrift 3 monatlich."),
        ("Baustraße aus Schotter 0/45, d = 30 cm", "420,00", "m2", "Geotextil als Trennlage."),
    ]),
    ("2", "Erdarbeiten", "erde", [
        ("Oberboden abtragen und seitlich lagern, d = 25 cm", "2.150,00", "m2", "Mieten höchstens 2,00 m hoch."),
        ("Baugrubenaushub Teilunterkeller, Bodenklasse 3 bis 5", "1.380,00", "m3", "Aushubtiefe bis 3,60 m."),
        ("Zulage Felsaushub, Bodenklasse 6 und 7", "85,00", "m3", "Nur auf Anordnung, Aufmaß mit Bodengutachter."),
        ("Fundamentaushub Streifenfundamente", "146,00", "m3", "Fundamentbreite 60 bis 90 cm."),
        ("Bodenaustausch mit Schotter 0/56", "390,00", "m3", "Verformungsmodul Ev2 mindestens 100 MN/m2."),
        ("Schottertragschicht 0/45 unter Bodenplatte, d = 30 cm", "985,00", "m2", "Ev2 mindestens 120 MN/m2."),
        ("Arbeitsräume verfüllen", "540,00", "m3", "Lagenweise, höchstens 30 cm je Lage."),
        ("Überschüssigen Boden abfahren, Z 0", "960,00", "m3", "Entsorgungsnachweis ist vorzulegen."),
        ("Bodenbelastung Z 1.1, Zulage Entsorgung", "120,00", "t", ""),
    ]),
    ("3", "Entwässerungskanalarbeiten", "rohr", [
        ("KG-Rohr PP SN 10, DN 110", "64,00", "m", ""),
        ("KG-Rohr PP SN 10, DN 125", "88,00", "m", ""),
        ("KG-Rohr PP SN 10, DN 160", "132,00", "m", ""),
        ("Bogen DN 160, 15 bis 45 Grad", "24,00", "St", ""),
        ("Abzweig DN 160/110", "18,00", "St", ""),
        ("Kontrollschacht DN 1000, Tiefe bis 2,50 m", "4,00", "St", "Abdeckung Klasse D 400."),
        ("Regenwasserzisterne Stahlbeton, 12 m3", "1,00", "St", "Nutzung für Toilettenspülung und Schulgarten."),
        ("Fettabscheider NS 4 für Mensaküche", "1,00", "St", "Einbau im Außenbereich, befahrbar."),
        ("Dichtheitsprüfung Grundleitungen", "1,00", "psch", ""),
    ]),
    ("4", "Gründung und Bodenplatte", "beton", [
        ("Sauberkeitsschicht C 12/15, d = 5 cm", "1.010,00", "m2", "Unter Bodenplatte und Aufzugsunterfahrt."),
        ("Streifenfundamente C 25/30, XC2, unbewehrt", "118,00", "m3", ""),
        ("Einzelfundamente Mensa C 25/30, XC2, 1,80 x 1,80 x 0,80 m", "8,00", "St", "Unter Stützen Achse 7 bis 10."),
        ("Bodenplatte Erdgeschoss C 30/37, XC4, XF1, d = 30 cm", "845,00", "m2",
         "Oberfläche maschinell geglättet. Stärke: 30 cm. Überwachungsklasse: ÜK 2."),
        ("Bodenplatte Teilunterkeller C 30/37 WU, XC4, d = 35 cm", "140,00", "m2",
         "Wasserundurchlässig, Beanspruchungsklasse 1, Rissbreite höchstens 0,20 mm."),
        ("Randschalung Bodenplatte bis 35 cm", "168,00", "m", ""),
        ("Fugenblech unbeschichtet, b = 30 cm", "96,00", "m", "In Arbeitsfuge Bodenplatte/Wand Teilunterkeller."),
        ("Aufzugsunterfahrt C 30/37 WU, 2,40 x 2,60 m", "1,00", "St", "Tiefe 1,20 m unter OK Bodenplatte."),
        ("Fundamenterder Edelstahl V4A 30 x 3,5 mm", "210,00", "m", "Durchgangsmessung mit Protokoll."),
    ]),
    ("5", "Wände und Stützen aus Stahlbeton", "beton", [
        ("Außenwand Teilunterkeller C 30/37 WU, d = 30 cm", "168,00", "m2", ""),
        ("Innenwand Teilunterkeller C 25/30, d = 20 cm", "92,00", "m2", ""),
        ("Außenwand Erdgeschoss C 25/30, XC1, d = 20 cm", "412,00", "m2", "Sichtbetonklasse SB 2 im Bereich Foyer."),
        ("Außenwand Obergeschoss C 25/30, XC1, d = 20 cm", "438,00", "m2", ""),
        ("Treppenhauswände C 25/30, d = 25 cm", "296,00", "m2", "Feuerwiderstand F 90-A."),
        ("Aufzugsschacht C 25/30, d = 25 cm", "118,00", "m2", "Vom Baukörper schalltechnisch getrennt."),
        ("Rundstützen Foyer C 45/55, D = 35 cm, SB 3", "6,00", "St", "Höhe 3,55 m, Schalrohr ohne Stoß."),
        ("Attika C 25/30, d = 20 cm, h = 0,65 m", "142,00", "m", "Oberseite mit 2 % Gefälle nach innen."),
    ]),
    ("6", "Decken und Unterzüge", "beton", [
        ("Decke über Teilunterkeller, Ortbeton C 25/30, d = 25 cm", "132,00", "m2", ""),
        ("Filigrandecke über Erdgeschoss C 25/30, d = 24 cm", "768,00", "m2",
         "Elementdicke 6 cm, Aufbeton 18 cm. Montageunterstützung ist einzurechnen."),
        ("Filigrandecke über Obergeschoss C 25/30, d = 22 cm", "752,00", "m2", "Elementdicke 6 cm, Aufbeton 16 cm."),
        ("Unterzug C 30/37, b/h = 30/55 cm", "38,50", "m3", "Einbauort: EG Achse B und C."),
        ("Deckenöffnung bis 0,50 m2", "46,00", "St", "Lage nach Schlitz- und Durchbruchsplan."),
        ("Kernbohrung D = 150 mm in Stahlbeton", "32,00", "St", ""),
        ("Balkonplatte Fluchttreppe mit Isokorb, d = 20 cm", "18,00", "m2", ""),
    ]),
    ("7", "Mauerarbeiten", "mauer", [
        ("Innenwand Kalksandstein KS 20-2,0, d = 17,5 cm", "684,00", "m2", "Rohdichteklasse 2,0 wegen Schallschutz."),
        ("Innenwand Kalksandstein KS 12-1,8, d = 11,5 cm", "356,00", "m2", ""),
        ("Schallschutzwand Musikraum KS 20-2,2, d = 24 cm", "74,00", "m2", "Bewertetes Schalldämm-Maß 57 dB."),
        ("Türsturz KS, lichte Breite bis 1,26 m", "58,00", "St", ""),
        ("Öffnung nachträglich herstellen bis 2,50 m2", "4,00", "St", ""),
    ]),
    ("8", "Treppen und Fertigteile", "beton", [
        ("Fertigteiltreppe Treppenhaus 1, 2 x 11 Steigungen", "2,00", "St", "Steigung 16,4/29 cm, Laufbreite 1,50 m."),
        ("Fertigteiltreppe Treppenhaus 2, 2 x 11 Steigungen", "2,00", "St", "Steigung 16,4/29 cm, Laufbreite 1,30 m."),
        ("Trittschalldämmelement für Treppenläufe", "16,00", "St", "Trittschallminderung mindestens 28 dB."),
        ("Sitzstufen Foyer, Sichtbetonfertigteil", "12,00", "St", "Kanten gefast 10 mm, rutschhemmend R 10."),
    ]),
    ("9", "Abdichtung und Dämmung", "abd", [
        ("Perimeterdämmung XPS unter Bodenplatte, d = 120 mm", "985,00", "m2",
         "Wärmeleitfähigkeit 0,036 W/(mK), Druckfestigkeit 500 kPa."),
        ("Perimeterdämmung XPS an Kelleraußenwand, d = 140 mm", "168,00", "m2", ""),
        ("Bitumendickbeschichtung W2.1-E", "168,00", "m2", "Trockenschichtdicke mindestens 4 mm."),
        ("Horizontalsperre unter Mauerwerk", "410,00", "m", ""),
        ("PE-Folie 0,2 mm, zweilagig", "1.010,00", "m2", "Stöße 20 cm überlappt."),
        ("Noppenbahn mit Vlies als Schutzschicht", "168,00", "m2", ""),
    ]),
    ("10", "Betonstahl und Einbauteile", "stahl", [
        ("Betonstabstahl B500B, alle Durchmesser", "68,50", "t", ""),
        ("Betonstahlmatten B500A", "41,20", "t", ""),
        ("Halfenschiene 38/17, feuerverzinkt", "124,00", "m", "Für Fassadenanschluss Mensa."),
        ("Kopfbolzendübel als Durchstanzbewehrung", "96,00", "St", ""),
    ]),
    ("11", "Stundenlohnarbeiten", "std", [
        ("Facharbeiterstunde", "120,00", "h", ""),
        ("Helferstunde", "80,00", "h", ""),
        ("Hydraulikbagger 14 t mit Fahrer", "40,00", "h", ""),
    ]),
]  # fmt: skip


def build_lv() -> None:
    pdf = Pdf("LV_Los03_Rohbauarbeiten.pdf", "LV: Los 3 Rohbauarbeiten", "12.01.2026")
    pdf.paragraph("Leistungsverzeichnis Los 3 – Rohbauarbeiten", bold=True, size=14, gap=8)
    pdf.paragraph("Vorbemerkungen", bold=True)
    for text in (
        "1.1 Das Gebäude ist zweigeschossig und teilunterkellert. Die Schule nebenan bleibt während der gesamten "
        "Bauzeit in Betrieb.",
        "1.2 Lärmintensive Arbeiten sind an Schultagen erst ab 13:30 Uhr zulässig. Während der Zeugniskonferenzen "
        "ruhen sie ganz.",
        "1.3 Maße der Statik gehen Maßen des Leistungsverzeichnisses nicht automatisch vor. Abweichungen sind der "
        "Bauleitung vor Ausführung anzuzeigen.",
    ):
        pdf.paragraph(text)
    pdf.space()
    pdf.row([(20, "Pos.Nr."), (105, "Menge"), (138, "Einheitspreis"), (172, "Gesamtpreis")], bold=True)
    for no, title, kind, positions in LV:
        pdf.need(30 * mm)
        pdf.space(2)
        pdf.row([(20, f"Untertitel {no}. {title}")], bold=True, size=10, gap=6)
        for i, (short, qty, unit, extra) in enumerate(positions, 1):
            head = pdf.wrap(short, 125, bold=True)
            body = pdf.wrap(f"{extra} {STANDARD[kind]}".strip(), 118)
            pdf.need((len(head) + len(body) + 2) * 4.4 * mm)
            pdf.row([(20, f"{no}.{i}."), (40, short)], bold=True)
            for line in body:
                pdf.row([(40, line)])
            pdf.row([(102, qty), (118, unit), (150, "€"), (188, "€")], gap=6)
        pdf.row([(60, f"Summe Untertitel {no}. {title}"), (188, "€")], gap=6)
    pdf.save()


# ------------------------------------------------------------------ Excel
def workbook(name: str, sheet: str, header: list[str], rows: list[list], widths: list[int]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, date):
                cell.number_format = "DD.MM.YYYY"
    for i, w in enumerate(widths):
        ws.column_dimensions["ABCDEFGHIJ"[i]].width = w
    ws.freeze_panes = "A2"
    wb.save(OUT / name)


DACH = [
    ("01.010", "Dampfsperre Bitumen-Schweißbahn mit Alu-Einlage", 1040, "m2"),
    ("01.020", "Gefälledämmung EPS 035, im Mittel 240 mm", 1040, "m2"),
    ("01.030", "Dachabdichtung FPO-Kunststoffbahn 2,0 mm, wurzelfest", 1120, "m2"),
    ("01.040", "Extensive Dachbegrünung, Substrat 10 cm", 780, "m2"),
    ("01.050", "Kiesstreifen 16/32, b = 50 cm", 148, "m"),
    ("01.060", "Dachablauf DN 100, beheizt", 9, "Stück"),
    ("01.070", "Notüberlauf Attika DN 150", 6, "Stück"),
    ("01.080", "Lichtkuppel mit RWA, 1,20 x 1,20 m", 5, "Stück"),
    ("01.090", "Sekurant Einzelanschlagpunkt", 22, "Stück"),
    ("01.100", "Unterkonstruktion Photovoltaik, ballastiert", 310, "m2"),
    ("02.010", "Hinterlüftete Fassade, Lärchenschalung vertikal, unbehandelt", 520, "m2"),
    ("02.020", "Mineralwolle WLS 032, d = 200 mm", 520, "m2"),
    ("02.030", "Faserzementplatten Sockel, anthrazitgrau", 96, "m2"),
    ("02.040", "Brandsperre aus Stahlblech je Geschoss", 134, "m"),
    ("03.010", "Holz-Alu-Fensterelement Klassenraum, 3,60 x 2,10 m", 28, "Stück"),
    ("03.020", "Holz-Alu-Fenster Nebenraum, 1,20 x 1,40 m", 19, "Stück"),
    ("03.030", "Pfosten-Riegel-Fassade Mensa, h = 4,20 m", 86, "m2"),
    ("03.040", "Außenraffstore, motorisch, mit Windwächter", 41, "Stück"),
    ("03.050", "Hauseingangstür Aluminium, zweiflügelig, 2,40 x 2,40 m", 2, "Stück"),
    ("03.060", "Fluchttür mit Panikstange, 1,20 x 2,20 m", 4, "Stück"),
]

# Nr, Vorgang, Arbeitstage, Start, Vorgänger
TASKS = [
    (1, "Baustelleneinrichtung", 10, date(2026, 3, 2), ""),
    (2, "Oberbodenabtrag und Aushub Teilunterkeller", 20, date(2026, 3, 16), "1"),
    (3, "Grundleitungen und Zisterne", 15, date(2026, 4, 13), "2"),
    (4, "Bodenplatte Teilunterkeller", 10, date(2026, 5, 4), "3"),
    (5, "Wände Teilunterkeller", 15, date(2026, 5, 18), "4"),
    (6, "Decke über Teilunterkeller", 10, date(2026, 6, 8), "5"),
    (7, "Bodenplatte Erdgeschoss", 15, date(2026, 6, 22), "6"),
    (8, "Wände Erdgeschoss", 25, date(2026, 7, 13), "7"),
    (9, "Decke über Erdgeschoss", 25, date(2026, 8, 17), "8"),
    (10, "Wände Obergeschoss", 25, date(2026, 9, 21), "9"),
    (11, "Decke über Obergeschoss", 20, date(2026, 10, 26), "10"),
    (12, "Holzbau Mensadach", 15, date(2026, 10, 5), "8"),
    (13, "Attika und Restarbeiten Rohbau", 10, date(2026, 11, 23), "11"),
    (14, "Dachabdichtung", 20, date(2026, 12, 7), "13"),
    (15, "Mauerwerk Innenwände Erdgeschoss", 20, date(2026, 10, 19), "9"),
    (16, "Mauerwerk Innenwände Obergeschoss", 20, date(2026, 11, 30), "11"),
    (17, "Fenstermontage Erdgeschoss", 15, date(2026, 11, 9), "9"),
    (18, "Fenstermontage Obergeschoss", 15, date(2026, 12, 7), "11"),
    (19, "Pfosten-Riegel-Fassade Mensa", 15, date(2026, 11, 2), "12"),
    (20, "Rohinstallation Elektro Erdgeschoss", 25, date(2026, 11, 30), "15,17"),
    (21, "Rohinstallation Heizung und Sanitär Erdgeschoss", 25, date(2026, 11, 30), "15,17"),
    (22, "Lüftungsleitungen und Zentralgerät", 40, date(2027, 1, 11), "14"),
    (23, "Rohinstallation Elektro Obergeschoss", 25, date(2027, 1, 11), "16,18"),
    (24, "Rohinstallation Heizung und Sanitär Obergeschoss", 25, date(2027, 1, 11), "16,18"),
    (25, "Innenputz Erdgeschoss", 20, date(2027, 1, 18), "20,21"),
    (26, "Innenputz Obergeschoss", 20, date(2027, 2, 15), "23,24"),
    (27, "Aufzug Montage", 20, date(2027, 2, 1), "13"),
    (28, "Estrich Erdgeschoss", 10, date(2027, 2, 15), "25"),
    (29, "Estrich Obergeschoss", 10, date(2027, 3, 15), "26"),
    (30, "Fassade Lärchenschalung", 40, date(2027, 2, 22), "18"),
    (31, "Abgehängte Akustikdecken", 25, date(2027, 4, 5), "22,29"),
    (32, "Fliesenarbeiten Sanitär und Küche", 25, date(2027, 4, 5), "28,29"),
    (33, "Bodenbeläge", 25, date(2027, 5, 10), "31"),
    (34, "Malerarbeiten", 30, date(2027, 5, 10), "31"),
    (35, "Innentüren", 15, date(2027, 6, 14), "33"),
    (36, "Kücheneinrichtung Mensa", 15, date(2027, 5, 17), "32"),
    (37, "Außenanlagen und Schulhof", 60, date(2027, 4, 12), "30"),
    (38, "Inbetriebnahme Haustechnik", 15, date(2027, 6, 28), "34"),
    (39, "Abnahmen Feuerwehr und Bauaufsicht", 5, date(2027, 7, 19), "38"),
    (40, "Übergabe an den Schulträger", 1, date(2027, 8, 2), "39"),
]


def workday_end(start: date, days: int) -> date:
    d = start
    while days > 1:
        d += timedelta(days=1)
        days -= d.weekday() < 5
    return d


# Raumbuch: Nr, Bezeichnung, Fläche, Boden, Wand, Decke, Tür
def rooms() -> list[list]:
    k = [
        "Linoleum, Farbton Sand",
        "Dispersionsfarbe weiß, Rückwand salbeigrün",
        "Akustikdecke Holzwolle weiß",
    ]
    wc = ["Feinsteinzeug 30 x 60 cm, R 10, grau", "Fliesen weiß bis 2,10 m", "Feuchtraumdecke GK"]
    neben = ["Linoleum, Farbton Schiefer", "Dispersionsfarbe weiß", "Akustikdecke Mineralfaser"]
    technik = ["Epoxidharzbeschichtung", "Anstrich weiß", "Rohdecke gestrichen"]
    treppe = ["Betonwerkstein R 10", "Sichtbeton lasiert", "Putz weiß"]
    data = [
        ("U.01", "Heizung und Übergabestation", 38.4, technik, "T30-1"),
        ("U.02", "Hausanschlussraum", 14.2, technik, "T30-1"),
        ("U.03", "Lager Hausmeister", 41.7, technik, "T30-1"),
        ("0.01", "Foyer", 142.6, ["Betonwerkstein geschliffen, R 9", "Sichtbeton SB 2", "Akustikdecke Holzlamellen"], "-"),
        ("0.02", "Mensa", 186.3, ["Kautschuk, Farbton Terrakotta", "Eschepaneele bis 1,20 m", "BSH-Träger sichtbar, Akustikfelder"], "T30-RS"),
        ("0.03", "Ausgabeküche", 48.5, ["Feinsteinzeug R 12 V4", "Fliesen weiß raumhoch", "Feuchtraumdecke GK"], "T30-1"),
        ("0.04", "Spülküche", 16.8, ["Feinsteinzeug R 12 V4", "Fliesen weiß raumhoch", "Feuchtraumdecke GK"], "Zargentür"),
        ("0.05", "Kühlraum", 7.9, ["Feinsteinzeug R 12 V4", "Paneel Edelstahl", "Paneel Edelstahl"], "Kühlraumtür"),
        ("0.06", "Klassenraum 1a", 64.8, k, "Schallschutztür 32 dB"),
        ("0.07", "Klassenraum 1b", 64.8, k, "Schallschutztür 32 dB"),
        ("0.08", "Klassenraum 2a", 65.2, k, "Schallschutztür 32 dB"),
        ("0.09", "Gruppenraum 1", 28.4, k, "Schallschutztür 32 dB"),
        ("0.10", "Gruppenraum 2", 27.9, k, "Schallschutztür 32 dB"),
        ("0.11", "Musikraum", 72.5, ["Eichenparkett geölt", "Akustikpaneele", "Akustikdecke Holzwolle weiß"], "Schallschutztür 42 dB"),
        ("0.12", "Sekretariat", 22.6, neben, "Zargentür"),
        ("0.13", "Schulleitung", 21.3, neben, "Zargentür"),
        ("0.14", "Sanitätsraum", 12.4, neben, "Zargentür"),
        ("0.15", "WC Mädchen EG", 18.7, wc, "Zargentür"),
        ("0.16", "WC Jungen EG", 17.9, wc, "Zargentür"),
        ("0.17", "WC barrierefrei EG", 5.8, wc, "Zargentür"),
        ("0.18", "Putzmittelraum EG", 4.6, wc, "Zargentür"),
        ("0.19", "Treppenhaus 1 EG", 24.8, treppe, "T90-RS"),
        ("0.20", "Treppenhaus 2 EG", 21.6, treppe, "T30-RS"),
        ("0.21", "Flur EG", 96.4, ["Linoleum, Farbton Sand", "Dispersionsfarbe, Farbe nach Freigabe", "Akustikdecke Mineralfaser"], "T30-RS"),
        ("1.01", "Klassenraum 2b", 64.8, k, "Schallschutztür 32 dB"),
        ("1.02", "Klassenraum 3a", 64.8, k, "Schallschutztür 32 dB"),
        ("1.03", "Klassenraum 3b", 65.2, k, "Schallschutztür 32 dB"),
        ("1.04", "Klassenraum 4a", 66.1, k, "Schallschutztür 32 dB"),
        ("1.05", "Klassenraum 4b", 64.8, k, "Schallschutztür 32 dB"),
        ("1.06", "Gruppenraum 3", 28.4, k, "Schallschutztür 32 dB"),
        ("1.07", "Gruppenraum 4", 27.9, k, "Schallschutztür 32 dB"),
        ("1.08", "Kunst- und Werkraum", 78.3, ["Kautschuk, Farbton Anthrazit", "Dispersionsfarbe weiß", "Akustikdecke Mineralfaser"], "Schallschutztür 37 dB"),
        ("1.09", "Bücherei", 54.7, ["Teppichfliesen, Farbton Petrol", "Dispersionsfarbe weiß", "Akustikdecke Holzlamellen"], "Zargentür"),
        ("1.10", "Lehrerzimmer", 58.2, neben, "Zargentür"),
        ("1.11", "Besprechung", 19.5, neben, "Zargentür"),
        ("1.12", "Serverraum", 9.8, ["Ableitfähiges Linoleum", "Dispersionsfarbe weiß", "Rohdecke gestrichen"], "T30-1"),
        ("1.13", "WC Mädchen OG", 18.7, wc, "Zargentür"),
        ("1.14", "WC Jungen OG", 17.9, wc, "Zargentür"),
        ("1.15", "WC Personal", 8.4, wc, "Zargentür"),
        ("1.16", "Lüftungszentrale", 52.3, technik, "T30-1"),
        ("1.17", "Treppenhaus 1 OG", 24.8, treppe, "T30-RS"),
        ("1.18", "Treppenhaus 2 OG", 21.6, treppe, "T30-RS"),
        ("1.19", "Flur OG", 104.9, ["Linoleum, Farbton Sand", "Dispersionsfarbe, Farbe nach Freigabe", "Akustikdecke Mineralfaser"], "T30-RS"),
    ]  # fmt: skip
    return [[n, b, str(a).replace(".", ","), *f, t] for n, b, a, f, t in data]


# ------------------------------------------------------------------ Fließtext-Dokumente
BAUBESCHREIBUNG = [
    ("1 Allgemeines", [
        "Die Stadt Musterstadt errichtet auf dem Grundstück Weinbergstraße 12 eine zweizügige Grundschule mit Mensa "
        "für 200 Kinder. Das Projekt ist frei erfunden.",
        "Bauherr ist die Stadt Musterstadt, Hochbauamt, vertreten durch Frau Keller. Architekt: Büro Lorenz + Partner, "
        "Herr Lorenz. Objektüberwachung und Bauleitung: Frau Yilmaz. Tragwerksplanung: Ingenieurbüro Brandt, Herr Brandt.",
        "Bruttogrundfläche 2.180 m2, Bruttorauminhalt 9.450 m3. Außenmaße 48,50 x 21,00 m, zwei Vollgeschosse und "
        "Teilunterkeller für die Haustechnik.",
        "Höhenbezug: OKFF Erdgeschoss = +/-0,00 = 184,35 m ü. NHN. Geschosshöhe EG 3,85 m, OG 3,70 m.",
    ]),
    ("2 Baugrund und Gründung", [
        "Laut Baugrundgutachten steht unter 40 cm Oberboden Lehm, ab etwa 2,80 m Tiefe verwitterter Schiefer an. "
        "Bemessungsgrundwasserstand 181,20 m ü. NHN.",
        "Gründung auf Stahlbetonbodenplatte mit Streifenfundamenten. Bodenplattendicke nach statischer Berechnung.",
        "Unter der Bodenplatte liegt eine Perimeterdämmung aus XPS mit 160 mm Dicke.",
    ]),
    ("3 Rohbau", [
        "Außenwände aus Stahlbeton, d = 20 cm. Tragende Innenwände aus Kalksandstein, d = 17,5 cm.",
        "Decken als Filigrandecken mit Aufbeton. Das Dach der Mensa tragen sichtbare Brettschichtholzträger, "
        "damit der Speisesaal stützenfrei bleibt.",
        "Treppen als Stahlbetonfertigteile mit Trittschallentkopplung.",
    ]),
    ("4 Dach", [
        "Flachdach mit 2 % Gefälle, Kunststoffabdichtung und extensiver Begrünung. Auf der Südhälfte steht eine "
        "Photovoltaikanlage mit 62 kWp.",
        "Die Entwässerung erfolgt innenliegend, Notüberläufe liegen in der Attika.",
    ]),
    ("5 Fassade und Fenster", [
        "Hinterlüftete Fassade aus unbehandelter Lärchenschalung, Sockel aus anthrazitgrauen Faserzementplatten.",
        "Fenster als Holz-Aluminium-Elemente mit Dreifachverglasung, Uw höchstens 0,80 W/(m2K). Innen Fichte weiß "
        "lasiert, außen Aluminium im Farbton DB 703.",
        "Außenliegender Sonnenschutz durch motorische Raffstores mit Windwächter, Steuerung raumweise.",
    ]),
    ("6 Ausbau", [
        "Oberflächen je Raum siehe Raumbuch. In Klassenräumen gilt eine Nachhallzeit von höchstens 0,55 s.",
        "Schwimmender Zementestrich, d = 65 mm, im gesamten Gebäude. Fußbodenheizung nur in Foyer und Mensa, "
        "sonst Heizkörper.",
        "Innentüren mit HPL-Oberfläche, lichte Breite mindestens 0,90 m, zu Klassenräumen 1,00 m.",
    ]),
    ("7 Technische Anlagen", [
        "Wärmeerzeugung über eine Sole-Wasser-Wärmepumpe mit 95 kW und zwölf Erdsonden je 110 m. Eine Gasheizung "
        "ist nicht vorgesehen.",
        "Zentrale Lüftungsanlage mit Wärmerückgewinnung, Rückwärmzahl 82 %, Luftmenge 25 m3/h je Person. "
        "CO2-Ampeln in allen Klassenräumen.",
        "Personenaufzug für 13 Personen, Tragkraft 1.000 kg, Kabine 1,10 x 2,10 m, barrierefrei nach DIN EN 81-70.",
        "LED-Beleuchtung mit Tageslichtregelung, 500 lx an der Tafel, 300 lx in den Klassenräumen.",
    ]),
    ("8 Brandschutz", [
        "Gebäudeklasse 3, Sonderbau Schule. Zwei bauliche Rettungswege über Treppenhaus 1 und 2.",
        "Treppenhauswände feuerbeständig (F 90), Türen zu Treppenhäusern dicht- und selbstschließend.",
        "Flächendeckende Brandmeldeanlage Kategorie 1 mit Aufschaltung zur Feuerwehr, Hausalarm mit Sprachdurchsage.",
    ]),
]  # fmt: skip

STATIK = [
    ("BP1", "Bodenplatte EG", "Stahlbeton C 30/37, XC4", "d = 35 cm", "Matten Q 524 A oben und unten"),
    ("BP2", "Bodenplatte Teilunterkeller", "C 30/37 WU, XC4", "d = 35 cm", "Rissbreite 0,20 mm"),
    ("W1", "Außenwände EG und OG", "C 25/30, XC1", "d = 20 cm", "Q 335 A beidseitig"),
    ("W2", "Wände Treppenhaus", "C 25/30", "d = 25 cm", "Aussteifung, F 90"),
    ("D1", "Decke über EG", "C 25/30", "d = 24 cm", "Filigran 6 + 18 cm, Spannweite 7,20 m"),
    ("D2", "Decke über OG", "C 25/30", "d = 22 cm", "Filigran 6 + 16 cm, Spannweite 6,80 m"),
    ("UZ1", "Unterzug Achse B, EG", "C 30/37", "30/55 cm", "unten 5 D 25, Bügel D 10/15"),
    ("UZ2", "Unterzug Achse C, EG", "C 30/37", "30/55 cm", "unten 4 D 25, Bügel D 10/15"),
    ("ST1", "Rundstützen Foyer", "C 45/55", "D = 35 cm", "8 D 20, F 90"),
    ("BSH1", "Dachträger Mensa", "Brettschichtholz GL 28c", "20/96 cm", "Spannweite 12,40 m, Abstand 3,10 m"),
    (
        "F1",
        "Einzelfundamente Mensa",
        "C 25/30, XC2",
        "1,80 x 1,80 x 0,80 m",
        "zulässige Bodenpressung 280 kN/m2",
    ),
]


def build_texts() -> None:
    pdf = Pdf("Baubeschreibung_Grundschule.pdf", "Baubeschreibung", "15.12.2025")
    pdf.paragraph("Baubeschreibung", bold=True, size=14, gap=8)
    for head, texts in BAUBESCHREIBUNG:
        pdf.need(22 * mm)
        pdf.paragraph(head, bold=True, size=11, gap=6)
        for t in texts:
            pdf.paragraph(t)
            pdf.space(1.5)
        pdf.space()
    pdf.save()

    pdf = Pdf("Statik_Positionsplan.pdf", "Statik: Positionsübersicht", "20.01.2026, Index B")
    pdf.paragraph("Tragwerksplanung – Positionsübersicht", bold=True, size=14, gap=8)
    pdf.paragraph("Nutzlasten: Klassenräume 3,0 kN/m2, Flure und Mensa 5,0 kN/m2, Bücherei 6,0 kN/m2. Schneelastzone 2, "
                  "Windzone 1. Schadensfolgeklasse CC2.")  # fmt: skip
    pdf.space()
    pdf.row(
        [(20, "Pos."), (36, "Bauteil"), (84, "Baustoff"), (126, "Abmessung"), (152, "Hinweis")], bold=True
    )
    for no, part, material, size, hint in STATIK:
        lines = pdf.wrap(hint, 40)
        pdf.row([(20, no), (36, part), (84, material), (126, size), (152, lines[0])])
        for extra in lines[1:]:
            pdf.row([(152, extra)])
        pdf.space(1)
    pdf.space()
    pdf.paragraph("Index B: Dicke der Bodenplatte EG (Pos. BP1) von 30 cm auf 35 cm erhöht, Grund: Einzellasten der "
                  "Mensastützen nach Baugrundgutachten.")  # fmt: skip
    pdf.save()

    pdf = Pdf(
        "Produktdatenblatt_Fenster_HA92.pdf", "Produktdatenblatt Fenstersystem HA 92", "Ausgabe 03/2025"
    )
    pdf.paragraph("Holz-Aluminium-Fenster HA 92 (fiktives Produkt)", bold=True, size=14, gap=8)
    for k, v in [
        ("Bautiefe", "92 mm"),
        ("Verglasung", "Dreifach-Isolierglas, 4/18/4/18/4, Argon"),
        ("Ug-Wert Glas", "0,60 W/(m2K)"),
        ("Uw-Wert Element 3,60 x 2,10 m", "0,90 W/(m2K)"),
        ("Schalldämm-Maß", "Rw = 38 dB"),
        ("Schlagregendichtheit", "Klasse 9A"),
        ("Einbruchhemmung", "RC 2 im Erdgeschoss lieferbar"),
        ("Oberfläche außen", "Aluminium pulverbeschichtet, alle RAL- und DB-Farbtöne"),
        ("Oberfläche innen", "Fichte, deckend oder lasiert"),
        ("Wartung", "Beschläge jährlich fetten, Dichtungen alle zwei Jahre prüfen"),
        ("Lieferzeit", "10 bis 12 Wochen nach technischer Klärung"),
    ]:
        pdf.row([(20, k), (90, v)], gap=6)
    pdf.save()


# ------------------------------------------------------------------ Protokolle (fortgeschrieben)
PROTOKOLLE = [
    (12, "08.09.2026", "Frau Keller, Herr Lorenz, Frau Yilmaz, Herr Nowak (Rohbau), Herr Brandt", [
        ("12.01", "Decke über Erdgeschoss: Lieferengpass bei Filigranplatten, neues Ende 25.09.2026. "
         "Rohbauer stellt zweite Kolonne.", "Fa. Musterbau", "25.09.2026", "offen"),
        ("12.02", "Aufzug: Werkplanung des Schachtgerüsts liegt nicht vor.", "Fa. Liftwerk", "22.09.2026", "offen"),
        ("12.03", "Farbkonzept Flure: Freigabe durch den Bauherrn steht aus.", "Frau Keller", "30.09.2026", "offen"),
        ("12.04", "Baustrom: Prüfprotokoll der Verteiler nachreichen.", "Fa. Musterbau", "15.09.2026", "offen"),
        ("12.05", "Felsaushub Teilunterkeller: Nachtrag 03 über 14.800 Euro netto eingereicht, Prüfung läuft.",
         "Frau Yilmaz", "22.09.2026", "in Arbeit"),
    ]),
    (13, "22.09.2026", "Frau Keller, Frau Yilmaz, Herr Nowak (Rohbau), Herr Brandt", [
        ("12.01", "Decke über Erdgeschoss: Zweiter Betonierabschnitt wegen Starkregen verschoben, "
         "neues Ende 02.10.2026.", "Fa. Musterbau", "02.10.2026", "offen"),
        ("12.02", "Aufzug: Werkplanung weiterhin nicht vorgelegt, schriftliche Mahnung ist raus.",
         "Fa. Liftwerk", "06.10.2026", "offen"),
        ("12.03", "Farbkonzept Flure: freigegeben, Farbton Salbeigrün NCS S 3010-G10Y in beiden Geschossen.",
         "Frau Keller", "-", "erledigt"),
        ("12.04", "Baustrom: Prüfprotokoll liegt vor.", "Fa. Musterbau", "-", "erledigt"),
        ("12.05", "Felsaushub Teilunterkeller: Nachtrag 03 geprüft und mit 13.250 Euro netto anerkannt.",
         "Frau Yilmaz", "-", "erledigt"),
        ("13.01", "Riss in Außenwand Achse C/4: Rissbreite 0,30 mm, Bewertung durch Tragwerksplaner.",
         "Herr Brandt", "29.09.2026", "offen"),
    ]),
    (14, "06.10.2026", "Frau Keller, Herr Lorenz, Frau Yilmaz, Herr Nowak (Rohbau), Frau Sommer (Fensterbau)", [
        ("12.01", "Decke über Erdgeschoss: am 02.10.2026 fertig betoniert.", "Fa. Musterbau", "-", "erledigt"),
        ("12.02", "Aufzug: Werkplanung liegt als Entwurf vor, Freigabe durch Architekt offen.",
         "Herr Lorenz", "20.10.2026", "in Arbeit"),
        ("13.01", "Riss in Außenwand Achse C/4: nicht tragwerksrelevant, wurde mit Epoxidharz verpresst.",
         "Herr Brandt", "-", "erledigt"),
        ("14.01", "Fenstermontage Erdgeschoss: Verglasung verspätet, neuer Beginn 23.11.2026, neues Ende 11.12.2026.",
         "Fa. Glasbau Nord", "23.11.2026", "offen"),
        ("14.02", "Geländer Treppenhaus 2: Detail für den Handlauf in Kinderhöhe fehlt.",
         "Herr Lorenz", "16.10.2026", "offen"),
        ("14.03", "Mensaküche: Lage des Fettabscheiders kollidiert mit der Feuerwehrzufahrt, neue Lage klären.",
         "Frau Yilmaz", "13.10.2026", "offen"),
    ]),
]  # fmt: skip


def build_protocols() -> None:
    for no, day, people, points in PROTOKOLLE:
        pdf = Pdf(f"Protokoll_Baubesprechung_{no}.pdf", f"Protokoll Baubesprechung Nr. {no}", day)
        pdf.paragraph(f"Protokoll der Baubesprechung Nr. {no}", bold=True, size=14, gap=8)
        pdf.paragraph(f"Datum: {day}, Ort: Bauleitungscontainer")
        pdf.paragraph(f"Teilnehmende: {people}")
        pdf.space()
        cols = (20, 34, 122, 152, 176)
        pdf.row(
            list(zip(cols, ("Nr.", "Punkt", "Zuständig", "Termin", "Status"), strict=True)), bold=True, gap=6
        )
        for nr, text, who, due, status in points:
            lines = pdf.wrap(text, 84)
            pdf.need((len(lines) + 1) * 4.4 * mm)
            pdf.row(list(zip(cols, (nr, lines[0], who, due, status), strict=True)))
            for line in lines[1:]:
                pdf.row([(34, line)])
            pdf.space(2)
        pdf.paragraph("Einwände gegen dieses Protokoll sind innerhalb von 7 Tagen schriftlich mitzuteilen.")
        pdf.save()


# ------------------------------------------------------------------ Pläne
def plan(name: str, title: str, blatt: str) -> Canvas:
    c = Canvas(str(OUT / name), pagesize=landscape(A3), invariant=1)
    c.setTitle(title)
    c.rect(10 * mm, 10 * mm, 400 * mm, 277 * mm)
    c.rect(290 * mm, 10 * mm, 120 * mm, 34 * mm)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(294 * mm, 35 * mm, title)
    c.setFont("Helvetica", 9)
    c.drawString(294 * mm, 28 * mm, PROJECT)
    c.drawString(294 * mm, 22 * mm, f"{blatt}, M 1:100, Stand 30.01.2026, Index C")
    c.drawString(294 * mm, 16 * mm, "Architekt: Büro Lorenz + Partner. Maße am Bau prüfen.")
    return c


def floor(name: str, title: str, blatt: str, cells: list[tuple], notes: list[str]) -> None:
    c = plan(name, title, blatt)
    s, ox, oy = 7.4 * mm, 26 * mm, 78 * mm  # 1 m im Gebäude
    c.setLineWidth(2.2)
    c.rect(ox, oy, 48.5 * s, 21 * s)
    c.setLineWidth(0.9)
    for x, y, w, h, lines in cells:
        c.rect(ox + x * s, oy + y * s, w * s, h * s)
        for i, text in enumerate(lines):
            size = 8.5 if i == 0 else 7.5
            font = "Helvetica-Bold" if i == 0 else "Helvetica"
            size = min(size, size * 0.92 * w * s / c.stringWidth(text, font, size))
            c.setFont(font, size)
            c.drawCentredString(
                ox + (x + w / 2) * s, oy + (y + h / 2) * s + (len(lines) / 2 - i) * 9 - 4, text
            )
    c.setFont("Helvetica", 9)
    c.drawCentredString(ox + 24.25 * s, oy - 9 * mm, "48,50 m")
    c.drawString(ox - 13 * mm, oy + 10 * s, "21,00 m")
    for i, note in enumerate(notes):
        c.drawString(16 * mm, (56 - i * 6) * mm, note)
    c.save()


def build_plans() -> None:
    area = {r[0]: (r[1], r[2]) for r in rooms()}

    def cell(x: float, y: float, w: float, h: float, no: str, *extra: str) -> tuple:
        label, size = area[no]
        return (x, y, w, h, [f"{no} {label}", f"{size} m2", *extra])

    floor("Ausfuehrungsplan_A-101_Grundriss_EG.pdf", "Grundriss Erdgeschoss", "Blatt A-101", [
        cell(0, 13, 15, 8, "0.02", "stützenfrei"),
        cell(0, 7.5, 9, 5.5, "0.03"), cell(9, 7.5, 6, 3, "0.04"), cell(9, 10.5, 6, 2.5, "0.05"),
        cell(15, 7.5, 8.5, 13.5, "0.01", "6 Rundstützen D = 35 cm"),
        cell(23.5, 13, 8.3, 8, "0.06"), cell(31.8, 13, 8.3, 8, "0.07"), cell(40.1, 13, 8.4, 8, "0.08"),
        cell(23.5, 10.4, 25, 2.6, "0.21", "lichte Flurbreite 2,60 m"),
        cell(0, 0, 9, 7.5, "0.11"), cell(9, 0, 6, 7.5, "0.19", "Tür TH1: T30-RS", "lichte Breite 1,20 m"),
        cell(15, 0, 4.3, 7.5, "0.12"), cell(19.3, 0, 4.2, 7.5, "0.13"),
        cell(23.5, 0, 5, 10.4, "0.09"), cell(28.5, 0, 5, 10.4, "0.10"),
        cell(33.5, 5.2, 5, 5.2, "0.15"), cell(33.5, 0, 5, 5.2, "0.16"),
        cell(38.5, 5.2, 4, 5.2, "0.14"), cell(38.5, 0, 4, 5.2, "0.17"),
        cell(42.5, 0, 6, 10.4, "0.20", "Tür TH2: T30-RS"),
    ], ["Lichte Raumhöhe Klassenräume 3,00 m, Mensa 4,20 m, Flur 2,75 m.",
        "Haupteingang Achse 4: zweiflügelig, lichte Durchgangsbreite 2,10 m, schwellenlos.",
        "Putzmittelraum 0.18 (4,6 m2) liegt unter Treppenhaus 2."])  # fmt: skip

    floor("Ausfuehrungsplan_A-102_Grundriss_OG.pdf", "Grundriss Obergeschoss", "Blatt A-102", [
        (0, 13, 15, 8, ["Luftraum Mensa", "Dach auf +4,60 m"]),
        cell(0, 7.5, 15, 5.5, "1.16"),
        cell(15, 13, 8.3, 8, "1.01"), cell(23.3, 13, 8.3, 8, "1.02"), cell(31.6, 13, 8.4, 8, "1.03"),
        cell(40, 13, 8.5, 8, "1.04"),
        cell(15, 10.4, 33.5, 2.6, "1.19", "lichte Flurbreite 2,60 m"),
        cell(0, 0, 9, 7.5, "1.08"), cell(9, 0, 6, 7.5, "1.17"),
        cell(15, 0, 8, 10.4, "1.05"), cell(23, 5.2, 5.5, 5.2, "1.06"), cell(23, 0, 5.5, 5.2, "1.07"),
        cell(28.5, 0, 6, 10.4, "1.09"), cell(34.5, 0, 4, 10.4, "1.10"),
        cell(38.5, 5.2, 4, 5.2, "1.13"), cell(38.5, 0, 4, 5.2, "1.14"),
        cell(42.5, 0, 6, 10.4, "1.18"),
    ], ["Lichte Raumhöhe Klassenräume 3,00 m, Flur 2,75 m.",
        "Räume 1.11, 1.12 und 1.15 siehe Detailplan A-112.",
        "Brüstungshöhe Fenster 0,90 m, Absturzsicherung bis 1,10 m."])  # fmt: skip

    c = plan("Ausfuehrungsplan_A-201_Schnitt_A-A.pdf", "Schnitt A-A", "Blatt A-201")
    s, ox, oy = 11 * mm, 60 * mm, 110 * mm
    for y, h, label in [
        (-0.35, 0.35, "Bodenplatte EG, C 30/37, d = 35 cm"),
        (-0.51, 0.16, "Perimeterdämmung XPS, d = 160 mm"),
        (3.35, 0.24, "Decke über EG, Filigran, d = 24 cm"),
        (7.05, 0.22, "Decke über OG, Filigran, d = 22 cm"),
        (7.27, 0.65, "Attika, h = 0,65 m"),
    ]:
        c.rect(ox, oy + y * s, 21 * s, h * s)
        c.setFont("Helvetica", 9)
        c.line(ox + 21 * s, oy + (y + h / 2) * s, ox + 22 * s, oy + (y + h / 2) * s + (6 if y > -0.4 else -8))
        c.drawString(ox + 22.2 * s, oy + (y + h / 2) * s + (3 if y > -0.4 else -11), label)
    for x in (0, 7, 13.8, 20.8):
        c.rect(ox + x * s, oy, 0.2 * s, 7.05 * s)
    c.setFont("Helvetica-Bold", 9)
    for y, label in [
        (0, "OKFF EG +/-0,00 = 184,35 m ü. NHN"),
        (3.85, "OKFF OG +3,85"),
        (7.92, "OK Attika +7,92"),
    ]:
        c.drawString(ox + 0.6 * s, oy + y * s + (8 if y != 7.92 else 14), label)
    c.setFont("Helvetica", 9)
    for i, note in enumerate(
        ["Fußbodenaufbau EG 18 cm: Belag, Zementestrich 65 mm, Trittschalldämmung 30 mm, Wärmedämmung 80 mm.",
         "Lichte Raumhöhe Klassenräume 3,00 m unter Akustikdecke.",
         "Außenwand: Stahlbeton 20 cm, Mineralwolle 200 mm, Hinterlüftung 40 mm, Lärchenschalung 24 mm."]
    ):  # fmt: skip
        c.drawString(16 * mm, (56 - i * 6) * mm, note)
    c.save()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    build_lv()
    build_texts()
    build_protocols()
    build_plans()
    workbook("LV_Los05_Dach_Fassade_Fenster.xlsx", "Los 5", ["Position", "Kurztext", "Menge", "Einheit"],
             [list(r) for r in DACH], [12, 64, 10, 10])  # fmt: skip
    workbook("Bauzeitenplan_Rev03.xlsx", "Terminplan", ["Nr", "Vorgang", "Dauer (AT)", "Start", "Ende", "Vorgänger"],
             [[n, name, d, s, workday_end(s, d), v or None] for n, name, d, s, v in TASKS],
             [6, 48, 12, 14, 14, 12])  # fmt: skip
    workbook("Raumbuch.xlsx", "Raumbuch", ["Raum", "Bezeichnung", "Fläche m2", "Boden", "Wand", "Decke", "Tür"],
             rooms(), [8, 30, 11, 40, 44, 36, 24])  # fmt: skip
    for f in sorted(OUT.iterdir()):
        print(f"{f.stat().st_size / 1024:7.0f} KB  {f.name}")


if __name__ == "__main__":
    main()
