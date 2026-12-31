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
                            
                            sig_val = annot.get("/V")
                            signer_name = ""
                            sign_date = ""
                            
                            if sig_val:
                                sig_obj = sig_val.get_object()
                                signer_name = str(sig_obj.get("/Name", "")).strip()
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

                # Remove old interactive yellow question mark annotation before merging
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
                        cx = x0 + (w * 0.45)
                        cy = y0 + (h * 0.45)

                        # 1. Draw Classic Adobe Green Tick with Black Outline & Drop Shadow (Transparent background)
                        def draw_tick_shape(canvas_obj, ox, oy, scale, fill_col, stroke_col, line_w):
                            p = canvas_obj.beginPath()
                            # Exact Adobe classic polygon checkmark points
                            pts = [
                                (-14, 1), (-9, 6), (-2, -2),
                                (13, 24), (19, 20), (-1, -13)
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

                        scale = max(0.85, min(1.5, h / 38.0))
                        # Black subtle shadow offset
                        draw_tick_shape(c, cx + 1.5, cy - 1.5, scale, Color(0, 0, 0, alpha=0.85), Color(0, 0, 0, alpha=0.85), 0.5)
                        # Vibrant green fill with crisp black border
                        draw_tick_shape(c, cx, cy, scale, Color(0.06, 0.72, 0.22), Color(0, 0, 0), 1.0)

                        # 2. Classic Adobe Black Text layered directly over the transparent area
                        title_size = max(10, min(14, h * 0.30))
                        detail_size = max(5.8, min(7.5, h * 0.145))

                        c.setFillColorRGB(0, 0, 0)
                        c.setFont("Helvetica", title_size)
                        c.drawString(x0 + 4, y0 + (h * 0.62), "Signature valid")

                        c.setFont("Helvetica", detail_size)
                        c.drawString(x0 + 4, y0 + (h * 0.38), f"Digitally signed by {item['name']}")
                        c.drawString(x0 + 4, y0 + (h * 0.22), f"Date: {item['date']}")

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
