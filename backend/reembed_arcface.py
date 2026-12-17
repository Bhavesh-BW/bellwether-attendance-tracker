#!/usr/bin/env python3
"""Offline utility to audit gallery collisions and re-embed a *_face.db cleanly with w600k_r50.onnx."""
import argparse
import base64
import datetime
import json
import math
import os
import shutil
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

ARCFACE_DST = np.array([
    [38.2946, 51.6963],
    [73.5318, 51.5014],
    [56.0252, 71.7366],
    [41.5493, 92.3655],
    [70.7299, 92.2041],
], dtype=np.float32)


def _normalize_face_lighting(warped_bgr: np.ndarray, reject_clipped: bool = False):
    """Match FaceTracker._normalize_face_lighting on luminance channel only."""
    if warped_bgr is None or warped_bgr.size == 0:
        return None
    lab = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    l_inner = l_chan[16:96, 16:96]
    if reject_clipped and float(np.mean(l_inner >= 250)) > 0.28:
        return None
    mean_l = float(np.mean(l_inner))
    if mean_l < 85.0:
        gamma = max(0.48, min(0.95, math.log(122.0 / 255.0) / math.log(max(mean_l, 12.0) / 255.0)))
        lut = np.clip(np.power(np.arange(256, dtype=np.float32) / 255.0, gamma) * 255.0, 0, 255).astype(np.uint8)
        l_chan = cv2.LUT(l_chan, lut)
        l_chan = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(4, 4)).apply(l_chan)
        return cv2.cvtColor(cv2.merge((l_chan, a_chan, b_chan)), cv2.COLOR_LAB2BGR)
    if mean_l > 180.0:
        gamma = max(1.12, min(2.20, math.log(135.0 / 255.0) / math.log(min(mean_l, 244.0) / 255.0)))
        lut = np.clip(np.power(np.arange(256, dtype=np.float32) / 255.0, gamma) * 255.0, 0, 255).astype(np.uint8)
        l_chan = cv2.LUT(l_chan, lut)
        l_chan = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(4, 4)).apply(l_chan)
        return cv2.cvtColor(cv2.merge((l_chan, a_chan, b_chan)), cv2.COLOR_LAB2BGR)
    return warped_bgr


def _decode_b64_bgr(b64_str: str):
    if not b64_str:
        return None
    raw = b64_str.split(',', 1)[1] if ',' in b64_str[:80] else b64_str
    arr = np.frombuffer(base64.b64decode(raw), dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _create_ort_session(model_path: str, cuda_dev: int = 0):
    avail = ort.get_available_providers()
    providers = (
        [('CUDAExecutionProvider', {'device_id': cuda_dev}), 'CPUExecutionProvider']
        if 'CUDAExecutionProvider' in avail
        else ['CPUExecutionProvider']
    )
    return ort.InferenceSession(model_path, providers=providers)


def _detect_primary_face(yunet, img: np.ndarray, arc_sess, arc_in_name: str, anchor_emb=None):
    """Detect best frontal face (prefer anchor match when >1 faces exist)."""
    for candidate in (cv2.copyMakeBorder(img, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=[0, 0, 0]), img):
        ch, cw = candidate.shape[:2]
        yunet.setInputSize((cw, ch))
        _, faces = yunet.detect(candidate)
        if faces is None or len(faces) == 0:
            continue
        chosen = None
        if len(faces) == 1:
            chosen = faces[0]
        elif anchor_emb is not None:
            best_s = -1.0
            for f in faces:
                emb = _embed_face(candidate, f, arc_sess, arc_in_name)
                if emb is not None:
                    s = float(np.dot(emb, anchor_emb))
                    if s > best_s:
                        best_s = s
                        chosen = f
            if best_s < 0.50:
                chosen = None
        if chosen is None:
            chosen = max(faces, key=lambda f: float(f[2] * f[3]))
        return candidate, chosen
    return None, None


def _embed_face(frame: np.ndarray, face: np.ndarray, arc_sess, arc_in_name: str):
    if len(face) < 14:
        return None
    pts = np.array(
        [[face[4], face[5]], [face[6], face[7]], [face[8], face[9]], [face[10], face[11]], [face[12], face[13]]],
        dtype=np.float32,
    )
    tform, _ = cv2.estimateAffinePartial2D(pts, ARCFACE_DST)
    if tform is None:
        return None
    warped = cv2.warpAffine(frame, tform, (112, 112), borderValue=0.0)
    norm_bgr = _normalize_face_lighting(warped, reject_clipped=False)
    if norm_bgr is None:
        return None
    rgb = cv2.cvtColor(norm_bgr, cv2.COLOR_BGR2RGB)
    blob = np.transpose((rgb.astype(np.float32) - 127.5) / 127.5, (2, 0, 1))[np.newaxis, ...]
    out = arc_sess.run(None, {arc_in_name: blob})[0][0].astype(np.float32)
    norm = float(np.linalg.norm(out))
    return (out / norm) if norm > 1e-6 else None


def audit_db_collisions(db_path: str, sim_cutoff: float = 0.445):
    """Print cross-employee collision statistics for active enrolled profiles."""
    conn = sqlite3.connect(db_path, timeout=15.0)
    rows = conn.execute(
        "SELECT id, name, embeddings_blob, embedding_json FROM unique_visitors "
        "WHERE COALESCE(is_enrolled, 0) = 1 AND COALESCE(is_ignored, 0) = 0"
    ).fetchall()
    conn.close()

    vecs, owners = [], []
    for eid, name, blob, ejson in rows:
        arr = None
        if blob and len(blob) >= 2048 and len(blob) % 2048 == 0:
            arr = np.frombuffer(blob, dtype=np.float32).reshape(-1, 512).copy()
        elif ejson:
            arr = np.asarray(json.loads(ejson), dtype=np.float32).reshape(-1, 512)
        if arr is None:
            continue
        norms = np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
        arr = arr / norms
        for i in range(len(arr)):
            vecs.append(arr[i])
            owners.append((eid, name or eid))

    if not vecs:
        print(f"[audit] {db_path}: 0 vectors loaded")
        return

    mat = np.stack(vecs, axis=0)
    n = len(owners)
    pairs_445, pairs_50, pairs_55 = {}, {}, {}
    for s in range(0, n, 512):
        e = min(n, s + 512)
        sim = mat[s:e] @ mat.T
        rs, cs = np.where(sim >= sim_cutoff)
        for r, c in zip(rs, cs):
            gi = s + int(r)
            ei = owners[gi][0]
            ej = owners[int(c)][0]
            if ei >= ej:
                continue
            sv = float(sim[r, c])
            key = (ei, ej)
            if sv > pairs_445.get(key, 0.0):
                pairs_445[key] = sv
            if sv >= 0.50 and sv > pairs_50.get(key, 0.0):
                pairs_50[key] = sv
            if sv >= 0.55 and sv > pairs_55.get(key, 0.0):
                pairs_55[key] = sv

    print(
        f"[audit] {db_path}: profiles={len(rows)}, vecs={n}, "
        f"pairs>={sim_cutoff}:{len(pairs_445)}, >=0.50:{len(pairs_50)}, >=0.55:{len(pairs_55)}"
    )


def reembed_db(db_path: str, arc_model_path: str, det_model_path: str, cuda_dev: int = 0, write: bool = False):
    if not write:
        audit_db_collisions(db_path)
        return

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = f"{db_path}.bak_reembed_{ts}"
    shutil.copy2(db_path, bak_path)
    print(f"[backup] {bak_path}")

    arc_sess = _create_ort_session(arc_model_path, cuda_dev=cuda_dev)
    arc_in_name = arc_sess.get_inputs()[0].name
    yunet = cv2.FaceDetectorYN_create(det_model_path, "", (320, 320), 0.38, 0.3, 100)

    conn = sqlite3.connect(db_path, timeout=30.0)
    rows = conn.execute(
        "SELECT id, photo_b64, crops_json FROM unique_visitors WHERE COALESCE(is_enrolled, 0) = 1"
    ).fetchall()

    updated, kept_empty, skipped_outlier = 0, 0, 0
    for eid, photo_b64, crops_json in rows:
        crops = json.loads(crops_json) if crops_json else []
        if not crops and photo_b64:
            crops = [photo_b64]
        embs = []
        for idx, c_b64 in enumerate(crops[:6]):
            img = _decode_b64_bgr(c_b64)
            if img is None:
                continue
            anchor = embs[0] if embs else None
            cand_img, face = _detect_primary_face(yunet, img, arc_sess, arc_in_name, anchor_emb=anchor)
            if face is None:
                continue
            emb = _embed_face(cand_img, face, arc_sess, arc_in_name)
            if emb is None:
                continue
            if embs and float(np.dot(emb, embs[0])) < 0.58:
                skipped_outlier += 1
                continue
            if any(float(np.dot(emb, prev)) > 0.985 for prev in embs):
                continue
            embs.append(emb)

        if embs:
            blob = np.stack(embs, axis=0).astype(np.float32).tobytes()
            ejson = json.dumps(embs[0].tolist())
            conn.execute(
                "UPDATE unique_visitors SET embeddings_blob = ?, embedding_json = ? WHERE id = ?",
                (sqlite3.Binary(blob), ejson, eid),
            )
            updated += 1
        else:
            kept_empty += 1

    conn.commit()

    # Also re-embed any active/inactive blacklist_watchlist rows if present in this DB
    has_wl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='blacklist_watchlist'"
    ).fetchone()
    if has_wl:
        wl_rows = conn.execute("SELECT id, photo_b64, crops_json FROM blacklist_watchlist").fetchall()
        wl_upd = 0
        for wid, pb64, cj in wl_rows:
            wcrops = json.loads(cj) if cj else ([pb64] if pb64 else [])
            w_embs = []
            for cb in wcrops[:6]:
                img = _decode_b64_bgr(cb)
                if img is None:
                    continue
                cand_img, face = _detect_primary_face(yunet, img, arc_sess, arc_in_name, anchor_emb=w_embs[0] if w_embs else None)
                if face is None:
                    continue
                emb = _embed_face(cand_img, face, arc_sess, arc_in_name)
                if emb is not None:
                    w_embs.append(emb)
            if w_embs:
                conn.execute(
                    "UPDATE blacklist_watchlist SET embedding_json = ? WHERE id = ?",
                    (json.dumps(w_embs[0].tolist()), wid),
                )
                wl_upd += 1
        conn.commit()
        print(f"[reembed] watchlist_updated={wl_upd}")

    conn.close()
    print(f"[reembed] updated={updated}, no_face_detected={kept_empty}, rejected_outliers={skipped_outlier}")
    audit_db_collisions(db_path)


def main():
    p = argparse.ArgumentParser(description="Audit and optionally re-embed a *_face.db using a stronger ArcFace ONNX model.")
    p.add_argument("--db", required=True, help="Path to SQLite face DB (e.g. data/gurugram_face.db)")
    p.add_argument("--model", default=str(Path(__file__).parent / "models" / "w600k_r50.onnx"), help="ArcFace ONNX path")
    p.add_argument("--det", default=str(Path(__file__).parent / "models" / "face_detection_yunet_2023mar.onnx"), help="YuNet ONNX path")
    p.add_argument("--gpu", type=int, default=0, help="CUDA device index")
    p.add_argument("--write", action="store_true", help="Actually rewrite embeddings (default is audit-only dry run)")
    args = p.parse_args()
    reembed_db(args.db, args.model, args.det, cuda_dev=args.gpu, write=args.write)


if __name__ == "__main__":
    main()
