"""Отрисовка векторных картинок Word (WMF/EMF — формулы Equation/MathType, схемы) через GDI+ Windows.

Встроенный рендер Pillow рисует формулы с наложением символов, GDI+ — так же, как Word.
На других ОС функция возвращает None, и используется запасной вариант Pillow.
"""
import ctypes
import sys
import threading

_lock = threading.Lock()
_token = None


class _StartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", ctypes.c_int), ("SuppressExternalCodecs", ctypes.c_int)]


class _BitmapData(ctypes.Structure):
    _fields_ = [("Width", ctypes.c_uint), ("Height", ctypes.c_uint), ("Stride", ctypes.c_int),
                ("PixelFormat", ctypes.c_int), ("Scan0", ctypes.c_void_p), ("Reserved", ctypes.c_void_p)]


class _Rect(ctypes.Structure):
    _fields_ = [("X", ctypes.c_int), ("Y", ctypes.c_int), ("Width", ctypes.c_int), ("Height", ctypes.c_int)]


PF_32BPP_ARGB = 0x26200A
MAX_SIDE = 3000


def _gdiplus():
    global _token
    g = ctypes.windll.gdiplus
    if _token is None:
        tok = ctypes.c_ulong()
        inp = _StartupInput(1, None, 0, 0)
        if g.GdiplusStartup(ctypes.byref(tok), ctypes.byref(inp), None) != 0:
            raise OSError("GDI+ недоступен")
        _token = tok
    return g


def render_metafile(data, scale=2.0):
    """Возвращает PIL.Image (RGBA, прозрачный фон) и масштаб, либо None, если GDI+ недоступен."""
    if sys.platform != "win32":
        return None
    from PIL import Image
    with _lock:
        try:
            g = _gdiplus()
        except Exception:
            return None
        shlwapi = ctypes.windll.shlwapi
        shlwapi.SHCreateMemStream.restype = ctypes.c_void_p
        buf = ctypes.create_string_buffer(data, len(data))
        stream = shlwapi.SHCreateMemStream(buf, len(data))
        if not stream:
            return None
        mf = ctypes.c_void_p()
        bmp = ctypes.c_void_p()
        gr = ctypes.c_void_p()
        try:
            if g.GdipCreateMetafileFromStream(ctypes.c_void_p(stream), ctypes.byref(mf)) != 0:
                return None
            w, h = ctypes.c_uint(), ctypes.c_uint()
            dx, dy = ctypes.c_float(), ctypes.c_float()
            g.GdipGetImageWidth(mf, ctypes.byref(w))
            g.GdipGetImageHeight(mf, ctypes.byref(h))
            g.GdipGetImageHorizontalResolution(mf, ctypes.byref(dx))
            g.GdipGetImageVerticalResolution(mf, ctypes.byref(dy))
            if not (w.value and h.value and dx.value and dy.value):
                return None
            # размер «как в Word» при 96 dpi, умноженный на scale для чёткости
            pw = w.value / dx.value * 96 * scale
            ph = h.value / dy.value * 96 * scale
            k = min(1.0, MAX_SIDE / max(pw, ph))
            pw, ph = max(1, round(pw * k)), max(1, round(ph * k))
            if g.GdipCreateBitmapFromScan0(pw, ph, 0, PF_32BPP_ARGB, None, ctypes.byref(bmp)) != 0:
                return None
            g.GdipGetImageGraphicsContext(bmp, ctypes.byref(gr))
            g.GdipGraphicsClear(gr, ctypes.c_uint(0x00FFFFFF))
            g.GdipSetSmoothingMode(gr, 4)          # AntiAlias
            g.GdipSetTextRenderingHint(gr, 4)      # AntiAlias (без ClearType — корректно на прозрачном фоне)
            g.GdipSetInterpolationMode(gr, 7)      # HighQualityBicubic
            if g.GdipDrawImageRectI(gr, mf, 0, 0, pw, ph) != 0:
                return None
            g.GdipDeleteGraphics(gr)
            gr = ctypes.c_void_p()
            rect = _Rect(0, 0, pw, ph)
            bd = _BitmapData()
            if g.GdipBitmapLockBits(bmp, ctypes.byref(rect), 1, PF_32BPP_ARGB, ctypes.byref(bd)) != 0:
                return None
            try:
                raw = ctypes.string_at(bd.Scan0, bd.Stride * ph)
                img = Image.frombuffer("RGBA", (pw, ph), raw, "raw", "BGRA", bd.Stride, 1).copy()
            finally:
                g.GdipBitmapUnlockBits(bmp, ctypes.byref(bd))
            if img.getbbox() is None:  # ничего не нарисовано
                return None
            return img, scale * k
        except Exception:
            return None
        finally:
            if gr:
                g.GdipDeleteGraphics(gr)
            if bmp:
                g.GdipDisposeImage(bmp)
            if mf:
                g.GdipDisposeImage(mf)
            # освобождаем IStream (Release — третий метод vtable)
            vtbl = ctypes.cast(ctypes.c_void_p(stream), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[0][2])
            release(stream)
