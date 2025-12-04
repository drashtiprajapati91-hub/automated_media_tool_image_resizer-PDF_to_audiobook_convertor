import os
import threading
import tempfile
import math
from tkinter import (
    Tk, StringVar, IntVar, ttk, filedialog, messagebox, BooleanVar, LEFT, RIGHT, BOTH, END
)
from PIL import Image
from PyPDF2 import PdfReader
from gtts import gTTS

SUPPORTED_IMAGE_INPUT = (".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp")

# Helper functions
def ensure_dir(path):
    os.makedirs(path, exist_ok=True)

def is_image_file(path):
    return os.path.splitext(path.lower())[1] in SUPPORTED_IMAGE_INPUT

def human_readable_size(num_bytes):
    for unit in ['B','KB','MB','GB']:
        if num_bytes < 1024.0:
            return f"{num_bytes:3.1f}{unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f}TB"

# Image processing logic
def process_images(
    file_paths, out_dir, resize_width, resize_height, keep_aspect,
    convert_format, quality, compress_only, callback=None
):
    
    ensure_dir(out_dir)
    total = len(file_paths)
    for idx, path in enumerate(file_paths, start=1):
        try:
            if callback:
                callback(f"Processing {idx}/{total}: {os.path.basename(path)}")
            if not is_image_file(path):
                if callback:
                    callback(f"Skipped (unsupported): {path}")
                continue

            img = Image.open(path)
            orig_mode = img.mode

            # determine format and output extension
            out_format = convert_format if convert_format != "auto" else img.format or "PNG"
            # Normalize format names
            out_fmt_name = out_format.upper()
            out_ext = {
                "JPEG": ".jpg",
                "JPG": ".jpg",
                "PNG": ".png",
                "WEBP": ".webp",
                "BMP": ".bmp",
                "TIFF": ".tiff"
            }.get(out_fmt_name, f".{out_format.lower()}")

            # Resize if requested and not compress_only
            if not compress_only and (resize_width > 0 or resize_height > 0):
                w, h = img.size
                if keep_aspect:
                    # compute new size keeping aspect ratio
                    if resize_width > 0 and resize_height > 0:
                        # choose scale factor that fits inside box
                        scale = min(resize_width / w, resize_height / h)
                        new_w = max(1, int(w * scale))
                        new_h = max(1, int(h * scale))
                    elif resize_width > 0:
                        scale = resize_width / w
                        new_w = resize_width
                        new_h = max(1, int(h * scale))
                    else:
                        scale = resize_height / h
                        new_h = resize_height
                        new_w = max(1, int(w * scale))
                else:
                    new_w = resize_width if resize_width > 0 else img.size[0]
                    new_h = resize_height if resize_height > 0 else img.size[1]
                img = img.resize((new_w, new_h), Image.LANCZOS)

            # Convert mode for JPEG if necessary
            save_kwargs = {}
            if out_fmt_name in ("JPEG", "JPG"):
                # convert RGBA->RGB to avoid errors
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    background = Image.new("RGB", img.size, (255,255,255))
                    background.paste(img, mask=img.split()[3] if img.mode == "RGBA" else None)
                    img = background
                else:
                    img = img.convert("RGB")
                save_kwargs["quality"] = quality
                save_kwargs["optimize"] = True
            else:
                if out_fmt_name == "WEBP":
                    save_kwargs["quality"] = quality

            src_name = os.path.splitext(os.path.basename(path))[0]
            out_name = f"{src_name}{out_ext}"
            out_path = os.path.join(out_dir, out_name)
            img.save(out_path, out_format, **save_kwargs)

            if callback:
                size_info = human_readable_size(os.path.getsize(out_path))
                callback(f"Saved: {out_name} ({size_info})")
        except Exception as e:
            if callback:
                callback(f"Error processing {path}: {e}")

    if callback:
        callback("Image processing completed.")

# PDF -> audio logic
def extract_text_from_pdf(pdf_path):
    reader = PdfReader(pdf_path)
    texts = []
    for p in reader.pages:
        try:
            t = p.extract_text() or ""
            texts.append(t)
        except Exception:
            texts.append("")
    return "\n\n".join(texts).strip()

def chunk_text(text, max_chars=1500):
    if not text:
        return []
    text = text.replace('\r', ' ')
    chunks = []
    start = 0
    length = len(text)
    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            last_period = text.rfind('.', start, end)
            last_q = text.rfind('?', start, end)
            last_ex = text.rfind('!', start, end)
            cut = max(last_period, last_q, last_ex)
            if cut <= start:
                cut = end
            else:
                cut = cut + 1
            chunk = text[start:cut].strip()
            start = cut
        else:
            chunk = text[start:end].strip()
            start = end
        if chunk:
            chunks.append(chunk)
    return chunks

def pdf_to_mp3(pdf_path, out_mp3_path, lang="en", tts_speed=False, callback=None):
    if callback:
        callback("Reading PDF...")
    text = extract_text_from_pdf(pdf_path)
    if not text:
        raise ValueError("No text found in PDF or PDF text extraction failed.")
    if callback:
        callback("Preparing text chunks for TTS...")
    chunks = chunk_text(text, max_chars=1500)
    if callback:
        callback(f"Text split into {len(chunks)} chunk(s). Converting to speech...")

    # Create a temporary directory to hold partial files
    tmpdir = tempfile.mkdtemp(prefix="pdf_audio_")
    part_files = []

    for i, chunk in enumerate(chunks, start=1):
        if callback:
            callback(f"Generating audio chunk {i}/{len(chunks)}...")
        try:
            tts = gTTS(text=chunk, lang=lang, slow=tts_speed)
            part_path = os.path.join(tmpdir, f"part_{i}.mp3")
            tts.save(part_path)
            part_files.append(part_path)
        except Exception as e:
            # cleanup and raise
            for p in part_files:
                try: os.remove(p)
                except: pass
            raise RuntimeError(f"gTTS failed on chunk {i}: {e}") from e

    # Merge mp3 files
    if callback:
        callback("Merging audio parts...")
    with open(out_mp3_path, "wb") as wfd:
        for p in part_files:
            with open(p, "rb") as fd:
                wfd.write(fd.read())

    # cleanup parts
    for p in part_files:
        try:
            os.remove(p)
        except:
            pass
    try:
        os.rmdir(tmpdir)
    except:
        pass

    if callback:
        callback(f"Saved MP3: {out_mp3_path}")

# GUI
class MediaToolGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Image & PDF→Audio Toolkit")
        self.root.geometry("780x520")

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill=BOTH, expand=True, padx=8, pady=8)

        self._build_image_tab()
        self._build_pdf_tab()

    # IMAGE TAB
    def _build_image_tab(self):
        image_frame = ttk.Frame(self.notebook)
        self.notebook.add(image_frame, text="Image Tools")

        left = ttk.Frame(image_frame, width=380)
        right = ttk.Frame(image_frame, width=380)
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=8, pady=8)
        right.pack(side=RIGHT, fill=BOTH, expand=True, padx=8, pady=8)

        # Left: file list + controls
        ttk.Label(left, text="Selected Images (multi-select)").pack(anchor="w")
        self.img_listbox = tk_listbox = tk = None

        self.img_listbox = ttk.Treeview(left, columns=("path",), show="headings", height=12)
        self.img_listbox.heading("path", text="Path")
        self.img_listbox.column("path", width=340)
        self.img_listbox.pack(fill=BOTH, expand=False)

        btn_frame = ttk.Frame(left)
        btn_frame.pack(fill="x", pady=6)
        ttk.Button(btn_frame, text="Add Images", command=self._add_images).pack(side=LEFT, padx=4)
        ttk.Button(btn_frame, text="Remove Selected", command=self._remove_selected_images).pack(side=LEFT, padx=4)
        ttk.Button(btn_frame, text="Clear List", command=self._clear_images).pack(side=LEFT, padx=4)

        # Right: settings & run
        sframe = ttk.LabelFrame(right, text="Options")
        sframe.pack(fill=BOTH, expand=True)

        # Output folder
        self.img_out_dir = StringVar(value=os.path.join(os.getcwd(), "image_output"))
        ttk.Label(sframe, text="Output folder:").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        ttk.Entry(sframe, textvariable=self.img_out_dir, width=40).grid(row=0, column=1, padx=6, pady=4)
        ttk.Button(sframe, text="Browse", command=self._browse_img_out).grid(row=0, column=2, padx=4)

        # Resize options
        ttk.Label(sframe, text="Resize width (px, 0=keep):").grid(row=1, column=0, sticky="w", padx=6)
        self.resize_w = IntVar(value=0)
        ttk.Entry(sframe, textvariable=self.resize_w, width=10).grid(row=1, column=1, sticky="w")
        ttk.Label(sframe, text="height (px, 0=keep):").grid(row=2, column=0, sticky="w", padx=6)
        self.resize_h = IntVar(value=0)
        ttk.Entry(sframe, textvariable=self.resize_h, width=10).grid(row=2, column=1, sticky="w")

        self.keep_aspect = BooleanVar(value=True)
        ttk.Checkbutton(sframe, text="Keep aspect ratio", variable=self.keep_aspect).grid(row=3, column=1, sticky="w", padx=6, pady=4)

        # Format & quality
        ttk.Label(sframe, text="Convert format:").grid(row=4, column=0, sticky="w", padx=6)
        self.convert_format = StringVar(value="auto")
        ttk.Combobox(sframe, textvariable=self.convert_format, values=["auto","JPEG","PNG","WEBP","BMP","TIFF"], state="readonly", width=12).grid(row=4, column=1, sticky="w")
        ttk.Label(sframe, text="JPEG quality (1-95):").grid(row=5, column=0, sticky="w", padx=6)
        self.jpeg_quality = IntVar(value=85)
        ttk.Entry(sframe, textvariable=self.jpeg_quality, width=10).grid(row=5, column=1, sticky="w")

        self.compress_only = BooleanVar(value=False)
        ttk.Checkbutton(sframe, text="Compress/convert only (don't resize)", variable=self.compress_only).grid(row=6, column=1, sticky="w", padx=6, pady=6)

        ttk.Button(sframe, text="Run", command=self._run_image_processing).grid(row=7, column=1, pady=10)

        # Status
        self.img_status = StringVar(value="Idle.")
        ttk.Label(right, textvariable=self.img_status, wraplength=360).pack(fill="x", padx=6, pady=8)

    def _add_images(self):
        paths = filedialog.askopenfilenames(title="Select images", filetypes=[("Image files", "*.png *.jpg *.jpeg *.bmp *.tiff *.webp"), ("All files","*.*")])
        for p in paths:
            if p:
                self.img_listbox.insert("", "end", values=(p,))

    def _remove_selected_images(self):
        for sel in self.img_listbox.selection():
            self.img_listbox.delete(sel)

    def _clear_images(self):
        for item in self.img_listbox.get_children():
            self.img_listbox.delete(item)

    def _browse_img_out(self):
        d = filedialog.askdirectory(title="Choose output folder")
        if d:
            self.img_out_dir.set(d)

    def _get_image_files(self):
        items = self.img_listbox.get_children()
        return [self.img_listbox.item(i)["values"][0] for i in items]

    def _run_image_processing(self):
        files = self._get_image_files()
        if not files:
            messagebox.showwarning("No files", "Please add images first.")
            return
        outdir = self.img_out_dir.get()
        if not outdir:
            messagebox.showwarning("Output folder", "Choose an output folder.")
            return

        # run in background thread to keep GUI responsive
        def worker():
            try:
                process_images(
                    file_paths=files,
                    out_dir=outdir,
                    resize_width=self.resize_w.get(),
                    resize_height=self.resize_h.get(),
                    keep_aspect=self.keep_aspect.get(),
                    convert_format=self.convert_format.get(),
                    quality=max(1, min(95, self.jpeg_quality.get())),
                    compress_only=self.compress_only.get(),
                    callback=self._update_img_status
                )
            except Exception as e:
                self._update_img_status(f"Error: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _update_img_status(self, txt):
        self.img_status.set(txt)

    # PDF TAB
    def _build_pdf_tab(self):
        pdf_frame = ttk.Frame(self.notebook)
        self.notebook.add(pdf_frame, text="PDF → Audio")

        top = ttk.Frame(pdf_frame)
        top.pack(fill="x", padx=8, pady=8)
        ttk.Label(top, text="Select PDF:").pack(side=LEFT)
        self.pdf_path_var = StringVar()
        ttk.Entry(top, textvariable=self.pdf_path_var, width=60).pack(side=LEFT, padx=6)
        ttk.Button(top, text="Browse", command=self._browse_pdf).pack(side=LEFT, padx=4)

        options = ttk.LabelFrame(pdf_frame, text="Options")
        options.pack(fill="x", padx=8, pady=4)

        ttk.Label(options, text="Output MP3 file:").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.mp3_out_var = StringVar(value=os.path.join(os.getcwd(), "audiobook.mp3"))
        ttk.Entry(options, textvariable=self.mp3_out_var, width=50).grid(row=0, column=1, padx=6, pady=4)
        ttk.Button(options, text="Browse", command=self._browse_mp3_out).grid(row=0, column=2, padx=4)

        ttk.Label(options, text="Language (gTTS code):").grid(row=1, column=0, sticky="w", padx=6)
        self.tts_lang = StringVar(value="en")
        ttk.Entry(options, textvariable=self.tts_lang, width=10).grid(row=1, column=1, sticky="w")

        self.tts_slow = BooleanVar(value=False)
        ttk.Checkbutton(options, text="Slow speech", variable=self.tts_slow).grid(row=2, column=1, sticky="w", padx=6, pady=4)

        ttk.Button(options, text="Convert PDF → MP3", command=self._run_pdf_to_audio).grid(row=3, column=1, pady=10)

        # Status & logs
        self.pdf_status = StringVar(value="Idle.")
        ttk.Label(pdf_frame, textvariable=self.pdf_status, wraplength=760).pack(fill="x", padx=8, pady=6)

    def _browse_pdf(self):
        p = filedialog.askopenfilename(title="Select PDF", filetypes=[("PDF files","*.pdf")])
        if p:
            self.pdf_path_var.set(p)

    def _browse_mp3_out(self):
        p = filedialog.asksaveasfilename(defaultextension=".mp3", filetypes=[("MP3 files","*.mp3")], title="Save MP3 as")
        if p:
            self.mp3_out_var.set(p)

    def _run_pdf_to_audio(self):
        pdf = self.pdf_path_var.get()
        out_mp3 = self.mp3_out_var.get()
        if not pdf or not os.path.isfile(pdf):
            messagebox.showwarning("No PDF", "Please choose a valid PDF file.")
            return
        if not out_mp3:
            messagebox.showwarning("No output", "Choose an output MP3 path.")
            return

        def worker():
            try:
                self._update_pdf_status("Starting conversion...")
                pdf_to_mp3(pdf, out_mp3, lang=self.tts_lang.get(), tts_speed=self.tts_slow.get(), callback=self._update_pdf_status)
                self._update_pdf_status("Conversion finished.")
                messagebox.showinfo("Done", f"Saved MP3:\n{out_mp3}")
            except Exception as e:
                self._update_pdf_status(f"Error: {e}")
                messagebox.showerror("Error", str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _update_pdf_status(self, txt):
        self.pdf_status.set(txt)


def main():
    root = Tk()
    # ttk styling
    style = ttk.Style()
    try:
        style.theme_use('clam')
    except:
        pass
    app = MediaToolGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()
