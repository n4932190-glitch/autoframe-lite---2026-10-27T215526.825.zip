from pathlib import Path
import re

def replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected one match, found {count}")
    return source.replace(old, new, 1)

renderer_path = Path("src/utils/videoRenderer.ts")
source = renderer_path.read_text()
source = replace_once(source,
    "import { Muxer, ArrayBufferTarget } from 'mp4-muxer';",
    "import { Muxer, ArrayBufferTarget, StreamTarget } from 'mp4-muxer';\nimport { Capacitor, registerPlugin } from '@capacitor/core';",
    "MP4 and Capacitor imports")
source = replace_once(source, "  audioName?: string;\n}",
    "  audioName?: string;\n  savedToDevice?: boolean;\n  deviceUri?: string;\n}", "ExportResult device fields")

bridge = """
interface NativeVideoExportBridge {
  start(options: { filename: string }): Promise<{ uri: string }>;
  write(options: { position: number; data: string }): Promise<{ written: number }>;
  finish(): Promise<{ uri: string; fileSize: number }>;
  abort(): Promise<void>;
}
const NativeVideoExport = registerPlugin<NativeVideoExportBridge>('NativeVideoExport');
function encodeMp4ChunkToBase64(bytes: Uint8Array): string {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, Math.min(i + 0x8000, bytes.length)));
  }
  return btoa(binary);
}
"""
source = replace_once(source, "\n}\n\n/**\n * Loads an image from a URL or Blob",
    "\n}\n" + bridge + "\n/**\n * Loads an image from a URL or Blob", "Native bridge declaration")

source = replace_once(source,
    "const effectiveBitrate = Math.round(bitrate * (fps === 60 ? 1.4 : fps === 25 ? 0.9 : 1.0));",
    "const effectiveBitrate = Math.round(bitrate * (fps === 60 ? 1.4 : fps === 25 ? 0.9 : 1.0) * 0.88);",
    "Conservative bitrate reduction")
source = replace_once(source,
    "  return candidates;\n}\n\nexport interface WorkingEncoderSetup",
    "  const hardwareCandidates = candidates.map((candidate) => ({\n"
    "    ...candidate,\n"
    "    hardwareAcceleration: 'prefer-hardware' as const,\n"
    "  }));\n\n"
    "  return [...hardwareCandidates, ...candidates];\n"
    "}\n\nexport interface WorkingEncoderSetup",
    "Hardware-first encoder candidates")

# Lazy image decoding keeps only the active full-resolution bitmap in memory.
source = replace_once(source,
    "  const loadedImages = await preloadSegmentImages(segments, images);",
    "  // Images are decoded lazily during rendering to cap full-resolution bitmap memory.",
    "Lazy image decode entry point")
if source.count("loadedImages: Map<string, HTMLImageElement>,") != 2:
    raise SystemExit("Expected two renderer image-map parameters.")
source = source.replace("loadedImages: Map<string, HTMLImageElement>,", "images: ImportedImage[],", 2)
call_pattern = re.compile(r"(return await renderWith(?:WebCodecs|MediaRecorder)\(\s*canvas,\s*ctx,\s*segments,\s*)loadedImages,")
source, calls = call_pattern.subn(r"\1images,", source)
if calls != 2:
    raise SystemExit(f"Expected two lazy-image renderer calls; found {calls}.")

web_loop = re.compile(
    r"(?m)^([ \t]*)const frameMicros = Math\.round\(1_000_000 / fps\);\n"
    r"\1const yieldInterval = videoWidth >= 1920 \|\| fps >= 60 \? 4 : 8;\n\n"
    r"\1for \(let frameIdx = 0; frameIdx < totalFrames; frameIdx\+\+\) \{"
)
def add_web_cache(m):
    i = m.group(1)
    return f"{i}const frameMicros = Math.round(1_000_000 / fps);\n{i}const yieldInterval = videoWidth >= 1920 || fps >= 60 ? 4 : 8;\n{i}let currentImageId: string | null = null;\n{i}let currentImage: HTMLImageElement | null = null;\n\n{i}for (let frameIdx = 0; frameIdx < totalFrames; frameIdx++) {{"
source, web_loops = web_loop.subn(add_web_cache, source, count=1)
if web_loops != 1:
    raise SystemExit(f"Could not insert WebCodecs lazy-image cache ({web_loops}).")

recorder_loop = re.compile(
    r"(?m)^([ \t]*)const frameIntervalMs = 1000 / fps;\n"
    r"\1const yieldInterval = videoWidth >= 1920 \|\| fps >= 60 \? 4 : 8;\n\n"
    r"\1try \{\n"
    r"\1  for \(let frameIdx = 0; frameIdx < totalFrames; frameIdx\+\+\) \{"
)
def add_recorder_cache(m):
    i = m.group(1)
    return f"{i}const frameIntervalMs = 1000 / fps;\n{i}const yieldInterval = videoWidth >= 1920 || fps >= 60 ? 4 : 8;\n{i}let currentImageId: string | null = null;\n{i}let currentImage: HTMLImageElement | null = null;\n\n{i}try {{\n{i}  for (let frameIdx = 0; frameIdx < totalFrames; frameIdx++) {{"
source, recorder_loops = recorder_loop.subn(add_recorder_cache, source, count=1)
if recorder_loops != 1:
    raise SystemExit(f"Could not insert MediaRecorder lazy-image cache ({recorder_loops}).")

lazy_lines = [
    "if (activeSeg.matchedImageId !== currentImageId) {",
    "  if (currentImage) {",
    "    currentImage.onload = null;",
    "    currentImage.onerror = null;",
    "    currentImage.removeAttribute('src');",
    "  }",
    "  currentImage = null;",
    "  currentImageId = activeSeg.matchedImageId;",
    "  const imageData = images.find((item) => item.id === currentImageId);",
    "  if (imageData) {",
    "    try {",
    "      currentImage = await loadImage(imageData.url);",
    "    } catch {",
    "      currentImageId = null;",
    "      throw new Error('Unable to load image ' + imageData.name + '. Please ensure it is a valid image.');",
    "    }",
    "  }",
    "}",
    "img = currentImage;",
]
lazy_pattern = re.compile(r"(?m)^([ \t]*)img = loadedImages\.get\(activeSeg\.matchedImageId\) \|\| null;$")
def lazy_replacement(m):
    i = m.group(1)
    return "\n".join(i + line for line in lazy_lines)
source, lazy_count = lazy_pattern.subn(lazy_replacement, source)
if lazy_count != 2:
    raise SystemExit(f"Expected two lazy image lookups; found {lazy_count}.")

# Bound encoder queues for Android handsets with slower video and audio encoders.
frame_marker = "const frame = new VideoFrame(canvas, {"
if source.count(frame_marker) != 1:
    raise SystemExit("Could not locate WebCodecs VideoFrame.")
source = source.replace(frame_marker,
    "while (videoEncoder.encodeQueueSize > 4 && !encoderError && !abortSignal?.aborted) {\n"
    "      await new Promise<void>((resolve) => setTimeout(resolve, 4));\n"
    "    }\n"
    "    if (abortSignal?.aborted || encoderError) {\n"
    "      if (videoEncoder.state !== 'closed') { try { videoEncoder.close(); } catch {} }\n"
    "      if (audioEncoder && audioEncoder.state !== 'closed') { try { audioEncoder.close(); } catch {} }\n"
    "      throw encoderError || new Error('Export was cancelled by user.');\n"
    "    }\n\n" + frame_marker, 1)
audio_marker = "const currentFrames = Math.min(chunkSize, maxSamplesToEncode - offset);"
if source.count(audio_marker) != 1:
    raise SystemExit("Could not locate audio encoder chunk loop.")
source = source.replace(audio_marker,
    "while (audioEncoder.encodeQueueSize > 8 && !encoderError && !abortSignal?.aborted) {\n"
    "        await new Promise<void>((resolve) => setTimeout(resolve, 4));\n"
    "      }\n"
    "      if (abortSignal?.aborted || encoderError) {\n"
    "        if (videoEncoder.state !== 'closed') { try { videoEncoder.close(); } catch {} }\n"
    "        if (audioEncoder.state !== 'closed') { try { audioEncoder.close(); } catch {} }\n"
    "        throw encoderError || new Error('Export was cancelled by user.');\n"
    "      }\n" + audio_marker, 1)

# StreamTarget writes MP4 chunks to Android MediaStore while frames are being encoded.
target_pattern = re.compile(
    r"  const sampleRate = audioBuffer \? audioBuffer\.sampleRate : 44100;\n\n"
    r"  const muxer = new Muxer\(\{\n"
    r"    target: new ArrayBufferTarget\(\),"
)
target_block = """  const sampleRate = audioBuffer ? audioBuffer.sampleRate : 44100;
  const now = new Date();
  const timeStr = now.toISOString().replace(/[-:T.]/g, '').slice(0, 14);
  const ratioLabel = aspectRatio.replace(':', 'x');
  const filename = 'AutoFrameLite_' + resolution + '_' + fps + 'fps_' + ratioLabel + '_' + timeStr + '.mp4';
  const useNativeStream = Capacitor.getPlatform() === 'android';
  let pendingWriteBytes = 0;
  let nativeWriteError: Error | null = null;
  let nativeWriteChain: Promise<void> = Promise.resolve();

  if (useNativeStream) {
    await NativeVideoExport.start({ filename });
  }

  const arrayBufferTarget = new ArrayBufferTarget();
  const streamTarget = useNativeStream
    ? new StreamTarget({
        onData: (data, position) => {
          const chunk = data.slice();
          const base64 = encodeMp4ChunkToBase64(chunk);
          pendingWriteBytes += chunk.byteLength;
          nativeWriteChain = nativeWriteChain
            .then(async () => {
              if (nativeWriteError) throw nativeWriteError;
              await NativeVideoExport.write({ position, data: base64 });
            })
            .catch((error) => {
              nativeWriteError = error instanceof Error ? error : new Error(String(error));
            })
            .finally(() => {
              pendingWriteBytes -= chunk.byteLength;
            });
        },
        chunked: true,
        chunkSize: 512 * 1024,
      })
    : null;
  const outputTarget = streamTarget || arrayBufferTarget;

  const muxer = new Muxer({
    target: outputTarget,"""
source, target_count = target_pattern.subn(target_block, source, count=1)
if target_count != 1:
    raise SystemExit("Could not locate the MP4 muxer target constructor.")
source = replace_once(source, "fastStart: 'in-memory',", "fastStart: false,", "Stream-compatible MP4 finalization")

# Backpressure applies while the video and audio muxer chunks are being written to Android.
stream_frame = "const frame = new VideoFrame(canvas, {"
# The frame marker now has the encoder queue guard. Add the pending storage queue guard immediately before it.
if source.count(stream_frame) != 1:
    raise SystemExit("Could not find VideoFrame after queue patch.")
source = source.replace(stream_frame,
    "if (useNativeStream) {\n"
    "      while (pendingWriteBytes > 4 * 1024 * 1024 && !nativeWriteError && !abortSignal?.aborted) {\n"
    "        await new Promise<void>((resolve) => setTimeout(resolve, 4));\n"
    "      }\n"
    "      if (nativeWriteError) throw nativeWriteError;\n"
    "      if (abortSignal?.aborted) throw new Error('Export was cancelled by user.');\n"
    "    }\n    " + stream_frame, 1)

# Wait for all chunks and publish the item when the file is complete.
final_start = source.index("  await videoEncoder.flush();", source.index("async function renderWithWebCodecs"))
buffer_start = source.index("  const buffer = muxer.target.buffer;", final_start)
filename_line = source.index("  const filename =", buffer_start)
filename_end = source.index("\n", filename_line) + 1
final_new = """  await videoEncoder.flush();
  videoEncoder.close();
  muxer.finalize();

  if (useNativeStream) {
    await nativeWriteChain;
    if (nativeWriteError) throw nativeWriteError;
    const savedFile = await NativeVideoExport.finish();
    onProgress?.({
      currentSec: totalDurationSec,
      totalSec: totalDurationSec,
      percentage: 100,
      currentFrame: totalFrames,
      totalFrames,
      status: 'Export complete — saved directly to Movies/AutoFrameLite.',
    });
    return {
      blob: new Blob([], { type: 'video/mp4' }),
      url: '',
      filename,
      durationSec: totalDurationSec,
      width: videoWidth,
      height: videoHeight,
      aspectRatio,
      resolution,
      fps,
      fileSize: savedFile.fileSize,
      hasAudio: !!audioBuffer,
      audioName,
      savedToDevice: true,
      deviceUri: savedFile.uri,
    };
  }

  const buffer = arrayBufferTarget.buffer;
  const blob = new Blob([buffer], { type: 'video/mp4' });
  const url = URL.createObjectURL(blob);
"""
source = source[:final_start] + final_new + source[filename_end:]
source = replace_once(source,
    "      console.warn('WebCodecs rendering failed, falling back to MediaRecorder:', err?.message || err);",
    "      if (Capacitor.getPlatform() === 'android') {\n"
    "        try { await NativeVideoExport.abort(); } catch {}\n"
    "      }\n"
    "      console.warn('WebCodecs rendering failed, falling back to MediaRecorder:', err?.message || err);",
    "Cleanup pending native file on fallback")
renderer_path.write_text(source)

# Save fallback exports (for unsupported devices/MediaRecorder) in bounded chunks.
app_path = Path("src/App.tsx")
app = app_path.read_text()
app = replace_once(app,
    "import React, { useState, useId, useRef, useEffect, useMemo } from 'react';",
    "import React, { useState, useId, useRef, useEffect, useMemo } from 'react';\n"
    "import { Capacitor } from '@capacitor/core';\n"
    "import { Filesystem, Directory, Encoding } from '@capacitor/filesystem';",
    "App Capacitor imports")
app = replace_once(app,
    "  const [errorMessage, setErrorMessage] = useState<string | null>(null);",
    "  const [errorMessage, setErrorMessage] = useState<string | null>(null);\n"
    "  const [saveMessage, setSaveMessage] = useState<string | null>(null);\n"
    "  const [isSavingVideo, setIsSavingVideo] = useState<boolean>(false);",
    "App save status state")

save_handler = """
  // Native MediaStore exports are already saved; this is the chunked fallback path.
  const handleSaveVideo = async () => {
    if (!exportResult || isSavingVideo || exportResult.savedToDevice) return;
    setIsSavingVideo(true);
    setSaveMessage(null);
    try {
      const ext = exportResult.blob.type.includes('webm') ? '.webm' : '.mp4';
      const baseName = (exportResult.filename || 'AutoFrame-Lite-video')
        .replace(/[\\\\/:*?"<>|]/g, '_')
        .replace(/\\\\.(webm|mp4)$/i, '');
      const safeName = baseName + ext;
      const videoBlob = exportResult.blob;
      if (!(videoBlob instanceof Blob) || videoBlob.size <= 0) {
        throw new Error('The exported video is empty or unavailable.');
      }
      if (Capacitor.isNativePlatform()) {
        const filePath = 'AutoFrameLite/' + safeName;
        const chunkSize = 768 * 1024;
        let offset = 0;
        try {
          while (offset < videoBlob.size) {
            const end = Math.min(offset + chunkSize, videoBlob.size);
            const bytes = new Uint8Array(await videoBlob.slice(offset, end).arrayBuffer());
            let binary = '';
            for (let i = 0; i < bytes.length; i += 0x8000) {
              binary += String.fromCharCode(...bytes.subarray(i, Math.min(i + 0x8000, bytes.length)));
            }
            const chunkBase64 = btoa(binary);
            if (offset === 0) {
              await Filesystem.writeFile({
                path: filePath,
                data: chunkBase64,
                directory: Directory.Documents,
                encoding: Encoding.BASE64,
                recursive: true,
              });
            } else {
              await Filesystem.appendFile({
                path: filePath,
                data: chunkBase64,
                directory: Directory.Documents,
                encoding: Encoding.BASE64,
              });
            }
            offset = end;
            setSaveMessage('Saving fallback copy to Documents… ' + Math.round((offset / videoBlob.size) * 100) + '%');
          }
        } catch (error) {
          try { await Filesystem.deleteFile({ path: filePath, directory: Directory.Documents }); } catch {}
          throw error;
        }
        await Filesystem.getUri({ path: filePath, directory: Directory.Documents });
        setSaveMessage('Video saved to Documents/AutoFrameLite.');
      } else {
        const url = URL.createObjectURL(videoBlob);
        const a = document.createElement('a');
        a.href = url;
        a.download = safeName;
        a.style.display = 'none';
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
        setSaveMessage('Download started. Check your Downloads folder.');
      }
    } catch (error: any) {
      const detail = error?.message || 'Unknown error';
      setSaveMessage('Automatic save failed: ' + detail);
      setErrorMessage('Could not save video: ' + detail);
    } finally {
      setIsSavingVideo(false);
    }
  };

  const lastAutoSavedBlobRef = useRef<Blob | null>(null);
  const autoSaveHandlerRef = useRef<(() => Promise<void>) | null>(null);
  autoSaveHandlerRef.current = handleSaveVideo;
  useEffect(() => {
    if (exportResult?.savedToDevice) {
      setSaveMessage('Video saved directly to Movies/AutoFrameLite during export.');
      return;
    }
    const blob = exportResult?.blob;
    if (!blob || isSavingVideo || lastAutoSavedBlobRef.current === blob) return;
    lastAutoSavedBlobRef.current = blob;
    void autoSaveHandlerRef.current?.();
  }, [exportResult, isSavingVideo]);

"""
app = replace_once(app, "  // Video generation handler", save_handler + "  // Video generation handler", "App auto-save handler")

app = replace_once(app,
    "              <a\n                href={exportResult.url}",
    "              {!exportResult.savedToDevice && (\n              <a\n                href={exportResult.url}",
    "Conditional export download link")
app = replace_once(app,
    "                <span>Download MP4</span>\n              </a>",
    "                <span>Download MP4</span>\n              </a>\n              )}",
    "End conditional export download link")

old_video = """                <video
                  data-testid="playable-video-player"
                  src={exportResult.url}
                  controls
                  autoPlay
                  loop
                  playsInline
                  className="w-full h-full object-contain"
                />"""
new_video = """                {exportResult.savedToDevice ? (
                  <div className="w-full h-full min-h-[180px] flex flex-col items-center justify-center gap-3 p-6 text-center text-emerald-300 bg-slate-950" role="status">
                    <CheckCircle2 className="w-10 h-10" />
                    <p className="text-sm font-semibold">Video saved directly to Movies/AutoFrameLite.</p>
                    <p className="text-xs text-slate-400">The MP4 is written while frames are encoded; no second save-copy step is needed.</p>
                  </div>
                ) : (
                  <video
                    data-testid="playable-video-player"
                    src={exportResult.url}
                    controls
                    autoPlay
                    loop
                    playsInline
                    className="w-full h-full object-contain"
                  />
                )}"""
app = replace_once(app, old_video, new_video, "Conditional export video preview")

retry_ui = """
              {saveMessage && (
                <p role="status" className="mt-2 text-sm text-emerald-300">{saveMessage}</p>
              )}
              {saveMessage?.startsWith('Automatic save failed:') && (
                <button
                  type="button"
                  onClick={handleSaveVideo}
                  disabled={isSavingVideo}
                  className="mt-3 inline-flex items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-3 font-semibold text-white disabled:opacity-60"
                >
                  <Download size={18} />
                  {isSavingVideo ? 'Saving video…' : 'Retry Save to Device'}
                </button>
              )}
"""
app = replace_once(app,
    "              {!exportResult.savedToDevice && (\n              <a\n                href={exportResult.url}",
    retry_ui + "              {!exportResult.savedToDevice && (\n              <a\n                href={exportResult.url}",
    "Fallback save progress and retry UI")
app_path.write_text(app)
print("Patched direct Android MediaStore streaming, lazy image decoding, encoder backpressure, hardware-first encoding, smaller output, and UI.")
