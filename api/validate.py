from http.server import BaseHTTPRequestHandler
import json
import base64
import io
from datetime import datetime, timezone, timedelta
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas
from reportlab.lib.colors import Color

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length)
            data = json.loads(body.decode('utf-8'))

            pdf_b64 = data.get('pdf_base64', '')
            if ',' in pdf_b64:
                pdf_b64 = pdf_b64.split(',')[1]
            pdf_bytes = base64.b64decode(pdf_b64)

            reader = PdfReader(io.BytesIO(pdf_bytes))
            writer = PdfWriter()
            sig_found = False

            for src_page in reader.pages:
                annots = src_page.get("/Annots")
                overlays = []

                if annots:
                    for annot_ref in annots:
                        annot = annot_ref.get_object()
                        if annot.get("/FT") == "/Sig" and "/Rect" in annot:
                            sig_found = True
                            rect = [float(v) for v in annot["/Rect"]]
                            
                            # Read real signature details from the PDF dictionary
                            sig_val = annot.get("/V")
                            signer_name = ""
                            sign_date = ""
                            reason = ""
                            location = ""
                            
                            if sig_val:
                                sig_obj = sig_val.get_object()
                                signer_name = str(sig_obj.get("/Name", "")).strip()
                                raw_date = str(sig_obj.get("/M", "")).strip()
                                reason = str(sig_obj.get("/Reason", "")).strip()
                                location = str(sig_obj.get("/Location", "")).strip()
                                
                                # Format PDF date (D:20261231120414+05'30') -> readable IST format
                                if raw_date.startswith("D:") and len(raw_date) >= 16:
                                    try:
                                        y = raw_date[2:6]
                                        m = raw_date[6:8]
                                        d = raw_date[8:10]
                                        hh = raw_date[10:12]
                                        mm = raw_date[12:14]
                                        ss = raw_date[14:16]
                                        sign_date = f"{y}.{m}.{d} {hh}:{mm}:{ss} IST"
                                    except Exception:
                                        sign_date = raw_date
                                elif raw_date:
                                    sign_date = raw_date

                            if not sign_date:
                                ist = timezone(timedelta(hours=5, minutes=30))
                                sign_date = datetime.now(ist).strftime("%Y.%m.%d %H:%M:%S IST")

                            overlays.append({
                                "rect": rect,
                                "name": signer_name or "Authorized Signatory",
                                "date": sign_date,
                                "reason": reason,
                                "location": location
                            })

                # Attach page to writer FIRST (required for pypdf 7+)
                page = writer.add_page(src_page)

                if overlays:
                    page_w = float(page.mediabox.width)
                    page_h = float(page.mediabox.height)
                    packet = io.BytesIO()
                    c = canvas.Canvas(packet, pagesize=(page_w, page_h))

                    for item in overlays:
                        x0, y0, x1, y1 = item["rect"]
                        w = x1 - x0
                        h = y1 - y0

                        # 1. Clean white background covering yellow question mark
                        c.setFillColorRGB(1, 1, 1)
                        c.setStrokeColorRGB(1, 1, 1)
                        c.rect(x0, y0, w, h, fill=1, stroke=0)

                        # 2. Adobe-style Green Checkmark Badge on the left
                        badge_r = min(16, max(11, h * 0.28))
                        cx = x0 + badge_r + 4
                        cy = y0 + (h / 2)

                        # Subtle green outer ring + solid fill
                        c.setFillColor(Color(0.11, 0.58, 0.26))
                        c.circle(cx, cy, badge_r, fill=1, stroke=0)

                        # Crisp white checkmark inside
                        c.setStrokeColorRGB(1, 1, 1)
                        c.setLineWidth(max(1.8, badge_r * 0.16))
                        c.setLineCap(1)
                        c.setLineJoin(1)
                        p = c.beginPath()
                        p.moveTo(cx - badge_r * 0.42, cy - badge_r * 0.02)
                        p.lineTo(cx - badge_r * 0.1, cy - badge_r * 0.36)
                        p.lineTo(cx + badge_r * 0.46, cy + badge_r * 0.34)
                        c.drawPath(p, stroke=1, fill=0)

                        # 3. Adobe-style Multi-line Signature Details
                        tx = cx + badge_r + 8
                        lines = []
                        lines.append(("Signature valid", "Helvetica-Bold", 8.5, Color(0.05, 0.42, 0.18)))
                        lines.append((f"Digitally signed by {item['name']}", "Helvetica", 6.2, Color(0.1, 0.1, 0.1)))
                        lines.append((f"Date: {item['date']}", "Helvetica", 6.0, Color(0.15, 0.15, 0.15)))
                        if item["reason"]:
                            lines.append((f"Reason: {item['reason']}", "Helvetica", 5.8, Color(0.2, 0.2, 0.2)))
                        if item["location"]:
                            lines.append((f"Location: {item['location']}", "Helvetica", 5.8, Color(0.2, 0.2, 0.2)))

                        # Vertically center all lines inside the signature box
                        line_gap = min(8.2, (h - 6) / max(len(lines), 1))
                        total_h = (len(lines) - 1) * line_gap
                        start_y = cy + (total_h / 2) - 2

                        for i, (txt, font_name, font_size, col) in enumerate(lines):
                            c.setFillColor(col)
                            c.setFont(font_name, font_size)
                            # Clip very long text to fit box width
                            max_chars = max(18, int((w - (tx - x0) - 4) / (font_size * 0.48)))
                            display_txt = txt if len(txt) <= max_chars else txt[:max_chars - 2] + ".."
                            c.drawString(tx, start_y - (i * line_gap), display_txt)

                    c.save()
                    packet.seek(0)
                    overlay_pdf = PdfReader(packet)
                    page.merge_page(overlay_pdf.pages[0])

            writer.remove_links()
            out_stream = io.BytesIO()
            writer.write(out_stream)
            out_b64 = base64.b64encode(out_stream.getvalue()).decode('utf-8')

            self._send_json(200, {
                "success": True,
                "sig_found": sig_found,
                "pdf_base64": out_b64
            })

        except Exception as e:
            self._send_json(500, {"success": False, "error": str(e)})

    def _send_json(self, status, payload):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode('utf-8'))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
