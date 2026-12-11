"""Binary replay format shared by the replay builder and the live server (market-visualizer .mvz, gzip-compressed).
Layout: b"MVIZ0001", uint32 meta_len, meta JSON (utf-8), zero padding to 8 bytes, then arrays at meta["arrays"][name]
= {offset, dtype, shape} (offsets relative to the end of the padded header). Quantisation (q = stored value):
  tick   int8   q = round(tick_sigma * 15), +/-8 sigma
  relvol uint8  q = round((log2(relvol) + 4) * 30) + 1, 0 = missing   (1/16x .. ~6x)
  vol    uint8  q = round((log2(vol) + 6) * 30) + 1, 0 = missing      (1.6% .. ~600% annualised)
  vov    uint8  q = round(vov * 100), 255 = missing
  corr   int8   q = round(corr * 127), -128 = missing
  price  float32; options arrays float32 with NaN = missing."""
import json, gzip, struct, numpy as np

def q_tick(x): return np.clip(np.round(np.nan_to_num(x) * 15), -120, 120).astype(np.int8)
def q_log(x, off):
    with np.errstate(divide="ignore", invalid="ignore"):
        q = np.round((np.log2(x) + off) * 30) + 1
    return np.where(np.isfinite(q), np.clip(q, 1, 255), 0).astype(np.uint8)
def q_vov(x): return np.where(np.isfinite(x), np.clip(np.round(x * 100), 0, 254), 255).astype(np.uint8)
def q_corr(x): return np.where(np.isfinite(x), np.clip(np.round(x * 127), -127, 127), -128).astype(np.int8)

def write(path, meta, arrays):
    blobs = []; off = 0; meta = dict(meta); meta["arrays"] = {}
    for k, a in arrays.items():
        a = np.ascontiguousarray(a); b = a.tobytes()
        meta["arrays"][k] = dict(offset=off, dtype=a.dtype.str, shape=list(a.shape))
        pad = (-len(b)) % 8; blobs.append(b + b"\0" * pad); off += len(b) + pad
    mj = json.dumps(meta, separators=(",", ":")).encode()
    head = b"MVIZ0001" + struct.pack("<I", len(mj)) + mj
    head += b"\0" * ((-len(head)) % 8)
    with gzip.open(path, "wb", compresslevel=6) as f:
        f.write(head); [f.write(b) for b in blobs]
