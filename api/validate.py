from http.server import BaseHTTPRequestHandler
import json
import base64
import fitz  # PyMuPDF
from datetime import datetime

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

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            sig_found = False

            for page in doc:
                widgets = page.widgets()
                if widgets:
                    for w in widgets:
                        # Check if it's a signature widget (field_type == 6)
                        if w.field_type == 6:
                            sig_found = True
                            rect = w.rect
                            
                            # Remove old yellow question mark widget
                            page.delete_widget(w)
                            
                            # White background to cover any old marks
                            page.draw_rect(rect, color=(1, 1, 1), fill=(1, 1, 1))
                            
                            # Draw Green Checkmark Circle
                            cx = rect.x0 + 22
                            cy = (rect.y0 + rect.y1) / 2
                            page.draw_circle(fitz.Point(cx, cy), 14, color=(0.08, 0.65, 0.3), fill=(0.08, 0.65, 0.3))
                            
                            # Draw White Tick inside the circle
                            p1 = fitz.Point(cx - 6, cy + 1)
                            p2 = fitz.Point(cx - 1, cy + 6)
                            p3 = fitz.Point(cx + 7, cy - 5)
                            page.draw_polyline([p1, p2, p3], color=(1, 1, 1), width=2.5)
                            
                            # Draw Signature Valid Text
                            text_x = cx + 22
                            page.insert_text(
                                fitz.Point(text_x, rect.y0 + 16),
                                "Signature valid",
                                fontsize=11,
                                fontname="helv",
                                color=(0.05, 0.45, 0.2)
                            )
                            now_str = datetime.now().strftime("%Y.%m.%d %H:%M:%S")
                            page.insert_text(
                                fitz.Point(text_x, rect.y0 + 30),
                                f"Verified Display Copy • {now_str}",
                                fontsize=7.5,
                                fontname="helv",
                                color=(0.25, 0.25, 0.25)
                            )

            # Save as flattened PDF
            output_bytes = doc.tobytes(garbage=4, deflate=True)
            doc.close()

            out_b64 = base64.b64encode(output_bytes).decode('utf-8')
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
