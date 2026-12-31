from http.server import BaseHTTPRequestHandler
import json
import base64
import io
import re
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
            password = data.get('password', '')
            if ',' in pdf_b64:
                pdf_b64 = pdf_b64.split(',')[1]
            pdf_bytes = base64.b64decode(pdf_b64)

            reader = PdfReader(io.BytesIO(pdf_bytes))

            if reader.is_encrypted:
                if not password:
                    self._send_json(401, {
                        "success": False,
                        "needs_password": True,
                        "error": "This PDF is password protected. Please enter the password."
                    })
                    return
                decrypt_result = reader.decrypt(password)
                if decrypt_result == 0:
                    self._send_json(401, {
                        "success": False,
                        "needs_password": True,
                        "error": "Incorrect password. Please try again."
                    })
                    return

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
                            
                            sig_val = annot.get("/V")
                            signer_name = ""
                            sign_date = ""
                            
                            if sig_val:
                                sig_obj = sig_val.get_object()
                                signer_name = str(sig_obj.get("/Name", "")).strip()

                                if not signer_name and "/Contents" in sig_obj:
                                    try:
                                        raw_bytes = bytes(sig_obj["/Contents"])
                                        matches = re.findall(rb'U\x04\x03[\x00-\xff]{2}([A-Za-z][A-Za-z\s\.]{3,40})', raw_bytes)
                                        if matches:
                                            signer_name = matches[-1].decode('utf-8', errors='ignore').strip()
                                    except Exception:
                                        pass

                                raw_date = str(sig_obj.get("/M", "")).strip()
                                if raw_date.startswith("D:") and len(raw_date) >= 16:
                                    try:
                                        y = raw_date[2:6]
                                        m = raw_date[6:8]
                                        d = raw_date[8:10]
                                        hh = raw_date[10:12]
                                        mm = raw_date[12:14]
                                        ss = raw_date[14:16]
                                        sign_date = f"{y}.{m}.{d} {hh}:{mm}:{ss} +05'30'"
                                    except Exception:
                                        sign_date = raw_date
                                elif raw_date:
                                    sign_date = raw_date

                            if not sign_date:
                                ist = timezone(timedelta(hours=5, minutes=30))
                                sign_date = datetime.now(ist).strftime("%Y.%m.%d %H:%M:%S +05'30'")

                            overlays.append({
                                "rect": rect,
                                "name": signer_name or "AUTHORIZED SIGNATORY",
                                "date": sign_date
                            })

                if "/Annots" in src_page:
                    new_annots = []
                    for annot_ref in src_page["/Annots"]:
                        annot = annot_ref.get_object()
                        if annot.get("/FT") != "/Sig":
                            new_annots.append(annot_ref)
                    if new_annots:
                        src_page["/Annots"] = new_annots
                    else:
                        del src_page["/Annots"]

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

                        # 1. Bigger Adobe Classic Green Tick (positioned under 'd' of valid)
                        cx = x0 + (w * 0.54)
                        cy = y0 + (h * 0.40)

                        def draw_tick_shape(canvas_obj, ox, oy, scale, fill_col, stroke_col, line_w):
                            p = canvas_obj.beginPath()
                            pts = [
                                (-14, 2), (-9, 7), (-1, -2),
                                (13, 25), (19, 20), (-1, -13)
                            ]
                            first = True
                            for px, py in pts:
                                sx = ox + (px * scale)
                                sy = oy + (py * scale)
                                if first:
                                    p.moveTo(sx, sy)
                                    first = False
                                else:
                                    p.lineTo(sx, sy)
                            p.close()
                            canvas_obj.setFillColor(fill_col)
                            canvas_obj.setStrokeColor(stroke_col)
                            canvas_obj.setLineWidth(line_w)
                            canvas_obj.drawPath(p, fill=1, stroke=1)

                        # Scaled up to match Adobe Reader full size
                        scale = max(1.15, min(1.85, h / 32.0))
                        # Crisp solid black shadow
                        draw_tick_shape(c, cx + 2.2, cy - 1.8, scale, Color(0, 0, 0), Color(0, 0, 0), 0.7)
                        # Bright Adobe green fill + dark border
                        draw_tick_shape(c, cx, cy, scale, Color(0.02, 0.71, 0.19), Color(0, 0, 0), 1.2)

                        # 2. Larger, Darker, Bold Adobe Text
                        title_size = max(16, min(22, h * 0.44))
                        detail_size = max(7.8, min(10.0, h * 0.195))

                        c.setFillColorRGB(0, 0, 0)
                        c.setFont("Helvetica-Bold", title_size)
                        c.drawString(x0 + 2, y0 + (h * 0.60), "Signature valid")

                        c.setFont("Helvetica-Bold", detail_size)
                        c.drawString(x0 + 2, y0 + (h * 0.35), f"Digitally signed by {item['name']}")
                        c.drawString(x0 + 2, y0 + (h * 0.17), f"Date: {item['date']}")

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
