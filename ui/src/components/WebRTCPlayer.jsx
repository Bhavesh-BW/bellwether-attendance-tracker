import React, { useEffect, useRef, useState } from 'react';
import { MediaMTXWebRTCReader } from '../utils/webrtcReader';

/** Dual-mode player: synchronous MJPEG with bbox when HUD is ON; clean WebRTC when HUD is OFF. */
export default function WebRTCPlayer({
  streamPath,
  cameraObj,
  cameraId,
  hudEnabled = false,
  paused = false,
  onResume = null,
  onClick,
  title = '',
  style = {}
}) {
  const videoRef = useRef(null);
  const imgRef = useRef(null);
  const readerRef = useRef(null);
  const [status, setStatus] = useState(paused ? 'paused' : (hudEnabled ? 'playing' : 'connecting')); // 'connecting' | 'playing' | 'fallback' | 'error' | 'paused'
  const [errorMessage, setErrorMessage] = useState('');

  const abortMjpeg = () => {
    if (imgRef.current) {
      try { imgRef.current.src = ''; } catch (_) {}
    }
  };

  // Resolve base camera ID for backend MJPEG endpoint
  const baseCamId = String(
    cameraId ||
    cameraObj?.id ||
    (streamPath ? String(streamPath).replace(/^live\//, '').replace(/_hud$/, '') : '') ||
    'staff'
  ).replace(/^live\//, '').replace(/_hud$/, '');

  useEffect(() => {
    if (paused) {
      if (readerRef.current) {
        try { readerRef.current.close(); } catch (_) {}
        readerRef.current = null;
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
      abortMjpeg();
      setStatus('paused');
      setErrorMessage('');
      return undefined;
    }

    // When HUD is enabled, use synchronous frame-locked MJPEG directly from backend.
    // Frame and bounding box are baked into the same JPEG buffer: 0ms drift / 100% synchronized.
    if (hudEnabled) {
      if (readerRef.current) {
        try { readerRef.current.close(); } catch (_) {}
        readerRef.current = null;
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
      setStatus('playing');
      setErrorMessage('');
      return () => {
        abortMjpeg();
      };
    }

    // When HUD is OFF, use ultra-low latency direct clean camera WebRTC from MediaMTX
    const rawPath = streamPath || cameraObj?.webrtc_path || cameraObj?.id || baseCamId;
    if (!rawPath) return undefined;

    setStatus('connecting');
    setErrorMessage('');

    const host = window.location.hostname || 'localhost';
    const isServer = ['31017', '31030', '31021'].includes(window.location.port) || host === '124.123.89.162';
    const targetPort = cameraObj?.webrtc_port || (isServer ? 32089 : 8889);
    const whepUrl = `http://${host}:${targetPort}/${rawPath}/whep`;

    let active = true;

    try {
      readerRef.current = new MediaMTXWebRTCReader({
        url: whepUrl,
        onError: (err) => {
          if (!active) return;
          console.warn(`[WebRTC ${rawPath}] Error:`, err);
          // If WebRTC fails, seamlessly fall back to backend MJPEG stream
          setStatus('fallback');
          setErrorMessage(String(err || 'WebRTC stream unavailable'));
        },
        onTrack: (evt) => {
          if (!active) return;
          if (videoRef.current && evt.streams && evt.streams[0]) {
            videoRef.current.srcObject = evt.streams[0];
            setStatus('playing');
            setErrorMessage('');
          }
        }
      });
    } catch (e) {
      if (!active) return;
      console.error(`[WebRTC ${rawPath}] Init error:`, e);
      setStatus('fallback');
      setErrorMessage(e.message);
    }

    return () => {
      active = false;
      if (readerRef.current) {
        try { readerRef.current.close(); } catch (_) {}
        readerRef.current = null;
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
      abortMjpeg();
    };
  }, [streamPath, cameraObj?.id, cameraObj?.webrtc_path, baseCamId, hudEnabled, paused]);

  return (
    <div
      onClick={onClick}
      title={title}
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        backgroundColor: '#070a13',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        overflow: 'hidden',
        userSelect: 'none',
        ...style
      }}
    >
      {/* 0. Paused Mode */}
      {paused && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundColor: '#070a13',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '8px',
            padding: '20px',
            textAlign: 'center',
            color: '#94a3b8',
            zIndex: 20
          }}
        >
          <div style={{ fontSize: '28px' }}>⏸️</div>
          <div style={{ fontSize: '13.5px', fontWeight: '800', color: '#f8fafc' }}>
            Live Feed Paused
          </div>
          <div style={{ fontSize: '11.5px', color: '#94a3b8', maxWidth: '280px', lineHeight: 1.45 }}>
            Video transfer stopped to save server bandwidth. Background AI face recognition continues 24/7.
          </div>
          {onResume && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onResume();
              }}
              style={{
                marginTop: '4px',
                padding: '6px 14px',
                borderRadius: '8px',
                border: 'none',
                backgroundColor: '#0284c7',
                color: '#ffffff',
                fontSize: '12px',
                fontWeight: '700',
                cursor: 'pointer'
              }}
            >
              ▶ Resume Feed
            </button>
          )}
        </div>
      )}

      {/* 1. HUD ON Mode: Synchronous Zero-Lag MJPEG Stream */}
      {!paused && hudEnabled && (
        <img
          ref={imgRef}
          key={`hud-${baseCamId}`}
          src={`/api/stream/feed?camera=${encodeURIComponent(baseCamId)}`}
          alt={title || baseCamId}
          onLoad={() => setStatus('playing')}
          onError={() => {
            if (paused) return;
            setStatus('error');
            setErrorMessage('Unable to connect to live AI HUD feed');
          }}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            display: status === 'error' ? 'none' : 'block',
            pointerEvents: 'none'
          }}
        />
      )}

      {/* 2. HUD OFF Mode: Ultra-Low Latency Direct Clean WebRTC Feed */}
      {!paused && !hudEnabled && (
        <video
          ref={videoRef}
          autoPlay
          playsInline
          muted
          onPlay={() => setStatus('playing')}
          onLoadedMetadata={() => setStatus('playing')}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            display: status === 'playing' ? 'block' : 'none',
            pointerEvents: 'none'
          }}
        />
      )}

      {/* 3. Fallback MJPEG (if WebRTC is offline when HUD is OFF) */}
      {!paused && !hudEnabled && status === 'fallback' && (
        <img
          ref={imgRef}
          key={`fallback-${baseCamId}`}
          src={`/api/stream/feed?camera=${encodeURIComponent(baseCamId)}`}
          alt={title || baseCamId}
          onError={() => {
            if (paused) return;
            setStatus('error');
            setErrorMessage('Camera feed offline');
          }}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            display: 'block',
            pointerEvents: 'none'
          }}
        />
      )}

      {/* Connecting Spinner Indicator */}
      {status === 'connecting' && (
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: '100%',
            height: '100%',
            backgroundColor: 'rgba(7, 10, 19, 0.75)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '12px',
            color: '#38bdf8',
            fontSize: '13px',
            fontWeight: '600',
            zIndex: 15
          }}
        >
          <div
            style={{
              width: '32px',
              height: '32px',
              border: '3px solid rgba(56, 189, 248, 0.2)',
              borderTopColor: '#38bdf8',
              borderRadius: '50%',
              animation: 'spin 0.8s linear infinite'
            }}
          />
          <span style={{ color: '#94a3b8', fontSize: '12px' }}>
            {hudEnabled ? 'Connecting Zero-Lag AI HUD Stream...' : 'Connecting Ultra-Low Latency WebRTC...'}
          </span>
        </div>
      )}

      {/* Offline / Error Indicator */}
      {status === 'error' && (
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: '100%',
            height: '100%',
            backgroundColor: '#070a13',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '8px',
            color: '#ef4444',
            padding: '16px',
            textAlign: 'center',
            zIndex: 15
          }}
        >
          <div style={{ fontSize: '28px' }}>📡</div>
          <div style={{ fontSize: '13px', fontWeight: '700', color: '#f87171' }}>
            Camera Stream Unavailable
          </div>
          <div style={{ fontSize: '11px', color: '#64748b', maxWidth: '260px' }}>
            {errorMessage.includes('404')
              ? 'WebRTC endpoint initializing or camera source offline'
              : errorMessage || 'RTSP signal offline; auto-reconnecting'}
          </div>
        </div>
      )}
    </div>
  );
}
