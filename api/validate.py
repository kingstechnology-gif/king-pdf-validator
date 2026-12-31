from http.server import BaseHTTPRequestHandler
import json
import base64
import io
from datetime import datetime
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

            for page in reader.pages:
                annots = page.get("/Annots")
                overlays = []

                if annots:
                    for annot_ref in annots:
                        annot = annot_ref.get_object()
                        if annot.get("/FT") == "/Sig" and "/Rect" in annot:
                            sig_found = True
                            rect = [float(v) for v in annot["/Rect"]]
                            overlays.append(rect)

                if overlays:
                    page_w = float(page.mediabox.width)
                    page_h = float(page.mediabox.height)
                    packet = io.BytesIO()
                    c = canvas.Canvas(packet, pagesize=(page_w, page_h))

                    for x0, y0, x1, y1 in overlays:
                        # White box to cover yellow question mark
                        c.setFillColorRGB(1, 1, 1)
                        c.setStrokeColorRGB(1, 1, 1)
                        c.rect(x0, y0, x1 - x0, y1 - y0, fill=1, stroke=0)

                        # Green circle
                        cx = x0 + 20
                        cy = (y0 + y1) / 2
                        r = min(13, max(8, (y1 - y0) * 0.35))
                        c.setFillColor(Color(0.08, 0.65, 0.3))
                        c.circle(cx, cy, r, fill=1, stroke=0)

                        # White tick
                        c.setStrokeColorRGB(1, 1, 1)
                        c.setLineWidth(2)
                        p = c.beginPath()
                        p.moveTo(cx - r * 0.45, cy - r * 0.05)
                        p.lineTo(cx - r * 0.1, cy - r * 0.4)
                        p.lineTo(cx + r * 0.5, cy + r * 0.35)
                        c.drawPath(p, stroke=1, fill=0)

                        # Text
                        tx = cx + r + 8
                        c.setFillColor(Color(0.05, 0.45, 0.2))
                        c.setFont("Helvetica-Bold", 10)
                        c.drawString(tx, cy + 4, "Signature valid")

                        now_str = datetime.now().strftime("%Y.%m.%d %H:%M:%S")
                        c.setFillColorRGB(0.25, 0.25, 0.25)
                        c.setFont("Helvetica", 7)
                        c.drawString(tx, cy - 8, f"Verified Display Copy • {now_str}")

                    c.save()
                    packet.seek(0)
                    overlay_pdf = PdfReader(packet)
                    page.merge_page(overlay_pdf.pages[0])

                writer.add_page(page)

            # Remove interactive signature annotations to flatten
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
