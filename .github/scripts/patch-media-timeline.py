from pathlib import Path
import re

def replace_once(text, old, new, label):
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected exactly one anchor, found {n}")
    return text.replace(old, new, 1)

# 1) Parser: keep the existing timestamp grammar, but allow image and video assets.
parser_text = r"""export type MediaKind = 'image' | 'video';

export interface ImportedImage {
  id: string;
  name: string;
  url: string;
  index: number; // 1-based order across all imported media
  width?: number;
  height?: number;
  mediaType?: MediaKind; // absent means image for older sample projects
  typeIndex?: number;   // 1-based index within images or videos
  durationSec?: number; // required for video clips
}

export interface TimelineSegment {
  id: string;
  lineIndex: number;
  rawLine: string;
  startSec: number;
  endSec: number;
  durationSec: number;
  imageLabel: string; // kept for compatibility with existing UI
  matchedImageId: string | null; // now points to either an image or video asset
  matchedImageName: string | null;
  matchedImageIndex: number | null;
  matchedImageType: MediaKind | null;
  sourceDurationSec?: number;
  playbackRate?: number;
  videoFitMode?: 'trimmed' | 'slowed' | 'normal';
}

export interface ParseResult {
  segments: TimelineSegment[];
  errors: string[];
  totalDurationSec: number;
  matchedCount: number;
  totalImagesCount: number; // retained name for compatibility; total selected media
  matchedImageCount: number;
  matchedVideoCount: number;
  isValid: boolean;
}

export function parseTimestampToSeconds(raw: string): number | null {
  if (!raw) return null;
  const clean = raw.trim().replace(',', '.');
  const parts = clean.split(':');

  if (parts.length === 3) {
    const hours = parseFloat(parts[0]);
    const minutes = parseFloat(parts[1]);
    const seconds = parseFloat(parts[2]);
    if (isNaN(hours) || isNaN(minutes) || isNaN(seconds)) return null;
    if (minutes < 0 || minutes >= 60 || seconds < 0 || seconds >= 60 || hours < 0) return null;
    return hours * 3600 + minutes * 60 + seconds;
  } else if (parts.length === 2) {
    const minutes = parseFloat(parts[0]);
    const seconds = parseFloat(parts[1]);
    if (isNaN(minutes) || isNaN(seconds)) return null;
    if (seconds < 0 || seconds >= 60 || minutes < 0) return null;
    return minutes * 60 + seconds;
  } else if (parts.length === 1) {
    const seconds = parseFloat(parts[0]);
    if (isNaN(seconds) || seconds < 0) return null;
    return seconds;
  }
  return null;
}

export function formatSecondsToTimestamp(totalSec: number): string {
  const rounded = Math.max(0, Math.round(totalSec));
  const h = Math.floor(rounded / 3600);
  const m = Math.floor((rounded % 3600) / 60);
  const s = rounded % 60;
  const pad = (n: number) => n.toString().padStart(2, '0');
  if (h > 0) return pad(h) + ':' + pad(m) + ':' + pad(s);
  return pad(m) + ':' + pad(s);
}

function mediaKind(item: ImportedImage): MediaKind {
  return item.mediaType === 'video' ? 'video' : 'image';
}

export function matchImageLabel(label: string, images: ImportedImage[]): ImportedImage | null {
  const trimmed = label.trim();
  if (!trimmed || images.length === 0) return null;

  const lowerLabel = trimmed.toLowerCase();
  for (const item of images) {
    const lowerName = item.name.toLowerCase();
    const withoutExtension = lowerName.replace(/\.[^/.]+$/, '');
    if (lowerName === lowerLabel || withoutExtension === lowerLabel) return item;
  }

  const typed = trimmed.match(/^(image|img|pic|picture|video|clip)\s*#?\s*(\d+)$/i);
  if (typed) {
    const kind: MediaKind = /^(video|clip)$/i.test(typed[1]) ? 'video' : 'image';
    const number = parseInt(typed[2], 10);
    const sameKind = images.filter((item) => mediaKind(item) === kind);
    const byTypeIndex = sameKind.find((item) => (item.typeIndex || item.index) === number);
    if (byTypeIndex) return byTypeIndex;
    // Compatibility fallback: older scripts may have used a single global index.
    return images.find((item) => item.index === number) || null;
  }

  const numberMatch = trimmed.match(/^#?\s*(\d+)$/);
  if (numberMatch) {
    const index = parseInt(numberMatch[1], 10);
    return images.find((item) => item.index === index) || images[index - 1] || null;
  }

  return null;
}

export function parseTimestampScript(scriptText: string, images: ImportedImage[]): ParseResult {
  const lines = scriptText.split('\n');
  const segments: TimelineSegment[] = [];
  const errors: string[] = [];
  const trimmedLines = lines
    .map((line, idx) => ({ raw: line, lineIndex: idx + 1 }))
    .filter((item) => item.raw.trim().length > 0 && !item.raw.trim().startsWith('#'));

  if (trimmedLines.length === 0) {
    return {
      segments: [],
      errors: ['The script is empty. Please paste timestamps and media labels.'],
      totalDurationSec: 0,
      matchedCount: 0,
      totalImagesCount: images.length,
      matchedImageCount: 0,
      matchedVideoCount: 0,
      isValid: false,
    };
  }

  for (const { raw, lineIndex } of trimmedLines) {
    const line = raw.trim();
    let timePart = '';
    let labelPart = '';

    if (line.includes('|')) {
      const parts = line.split('|');
      timePart = parts[0].trim();
      labelPart = parts.slice(1).join('|').trim();
    } else if (line.includes(',')) {
      const parts = line.split(',');
      timePart = parts[0].trim();
      labelPart = parts.slice(1).join(',').trim();
    } else {
      const match = line.match(/^([\d:.,\s]+(?:-|–|—|to|->)[\d:.,\s]+)(.*)$/i);
      if (match) {
        timePart = match[1].trim();
        labelPart = match[2].trim().replace(/^[:|\-\s]+/, '');
      } else {
        errors.push('Line ' + lineIndex + ': Unrecognized line format "' + line + '". Expected "START - END | Image 1" or "START - END | Video 1".');
        continue;
      }
    }

    if (!labelPart) {
      errors.push('Line ' + lineIndex + ': Missing image/video label for timestamp "' + timePart + '".');
      continue;
    }

    const timeSplit = timePart.split(/\s*(?:-|–|—|->|\bto\b)\s*/);
    if (timeSplit.length < 2) {
      errors.push('Line ' + lineIndex + ': Invalid timestamp range "' + timePart + '". Expected "START - END".');
      continue;
    }

    const startSec = parseTimestampToSeconds(timeSplit[0]);
    const endSec = parseTimestampToSeconds(timeSplit[1]);
    if (startSec === null) {
      errors.push('Line ' + lineIndex + ': Invalid start timestamp "' + timeSplit[0] + '". Use HH:MM:SS or MM:SS.');
      continue;
    }
    if (endSec === null) {
      errors.push('Line ' + lineIndex + ': Invalid end timestamp "' + timeSplit[1] + '". Use HH:MM:SS or MM:SS.');
      continue;
    }
    if (endSec <= startSec) {
      errors.push(
        'Line ' + lineIndex + ': End time (' + formatSecondsToTimestamp(endSec) +
        ') must be greater than start time (' + formatSecondsToTimestamp(startSec) + ').'
      );
      continue;
    }

    const matched = matchImageLabel(labelPart, images);
    if (!matched) {
      errors.push('Line ' + lineIndex + ': Media "' + labelPart + '" not found in selected images/videos.');
    }

    const durationSec = endSec - startSec;
    let sourceDurationSec: number | undefined;
    let playbackRate: number | undefined;
    let videoFitMode: 'trimmed' | 'slowed' | 'normal' | undefined;
    const matchedType = matched ? mediaKind(matched) : null;

    if (matched && matchedType === 'video') {
      sourceDurationSec = matched.durationSec;
      if (!sourceDurationSec || !Number.isFinite(sourceDurationSec) || sourceDurationSec <= 0) {
        errors.push('Line ' + lineIndex + ': Could not read the duration of video "' + matched.name + '". Re-import a supported video clip.');
      } else if (sourceDurationSec > durationSec + 0.001) {
        playbackRate = 1;
        videoFitMode = 'trimmed';
      } else if (sourceDurationSec < durationSec - 0.001) {
        playbackRate = sourceDurationSec / durationSec;
        videoFitMode = 'slowed';
      } else {
        playbackRate = 1;
        videoFitMode = 'normal';
      }
    }

    segments.push({
      id: 'seg_' + lineIndex + '_' + startSec + '_' + endSec,
      lineIndex,
      rawLine: raw,
      startSec,
      endSec,
      durationSec,
      imageLabel: labelPart,
      matchedImageId: matched ? matched.id : null,
      matchedImageName: matched ? matched.name : null,
      matchedImageIndex: matched ? matched.index : null,
      matchedImageType: matchedType,
      sourceDurationSec,
      playbackRate,
      videoFitMode,
    });
  }

  segments.sort((a, b) => a.startSec - b.startSec);
  for (let i = 0; i < segments.length - 1; i++) {
    const current = segments[i];
    const next = segments[i + 1];
    if (current.endSec > next.startSec) {
      errors.push(
        'Overlap detected between Line ' + current.lineIndex + ' (ends at ' +
        formatSecondsToTimestamp(current.endSec) + ') and Line ' + next.lineIndex +
        ' (starts at ' + formatSecondsToTimestamp(next.startSec) + ').'
      );
    }
  }

  const matchedSegments = segments.filter((segment) => segment.matchedImageId !== null);
  const matchedImageCount = matchedSegments.filter((segment) => segment.matchedImageType !== 'video').length;
  const matchedVideoCount = matchedSegments.filter((segment) => segment.matchedImageType === 'video').length;
  const totalDurationSec = segments.length > 0 ? Math.max(...segments.map((segment) => segment.endSec)) : 0;
  const isValid = errors.length === 0 && segments.length > 0 && matchedSegments.length === segments.length;

  return {
    segments,
    errors,
    totalDurationSec,
    matchedCount: matchedSegments.length,
    totalImagesCount: images.length,
    matchedImageCount,
    matchedVideoCount,
    isValid,
  };
}
"""
Path('src/utils/parser.ts').write_text(parser_text)
print('Parser replaced with mixed media matching and deterministic video timing.')


# 2) App UI/import: accept mixed media, capture dimensions/duration, and show validation.
app_path = Path('src/App.tsx')
app = app_path.read_text()
# Capacitor Filesystem treats base64 as the default binary input when encoding is omitted.
# The existing workflow's Encoding.BASE64 enum member does not exist in Capacitor 8.
app = app.replace(
    "import { Filesystem, Directory, Encoding } from '@capacitor/filesystem';",
    "import { Filesystem, Directory } from '@capacitor/filesystem';"
)
app, base64_encoding_count = app.replace("encoding: Encoding.BASE64", "encoding: undefined"), app.count("encoding: Encoding.BASE64")
if base64_encoding_count != 2:
    raise SystemExit("Expected two existing non-existent Encoding.BASE64 references; found " + str(base64_encoding_count))

start = app.index('  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {')
end = app.index('  const handleLoadSampleImages = () => {', start)
handler = r"""  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;

    const fileList = Array.from(files);
    const newImages: ImportedImage[] = [];
    let imageIndex = 0;
    let videoIndex = 0;
    const importErrors: string[] = [];

    for (let index = 0; index < fileList.length; index++) {
      const file = fileList[index];
      const isVideo = file.type.startsWith('video/') || /\.(mp4|m4v|mov|webm|3gp)$/i.test(file.name);
      const isImage = file.type.startsWith('image/') || /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name);
      if (!isVideo && !isImage) {
        importErrors.push(file.name + ': unsupported media type');
        continue;
      }

      const url = URL.createObjectURL(file);
      try {
        let width = 0;
        let height = 0;
        let durationSec: number | undefined;

        if (isVideo) {
          const metadata = await new Promise<{ width: number; height: number; durationSec: number }>((resolve, reject) => {
            const probe = document.createElement('video');
            probe.preload = 'metadata';
            probe.muted = true;
            probe.playsInline = true;
            probe.onloadedmetadata = () => {
              const result = {
                width: probe.videoWidth,
                height: probe.videoHeight,
                durationSec: probe.duration,
              };
              probe.pause();
              probe.removeAttribute('src');
              probe.load();
              if (!Number.isFinite(result.durationSec) || result.durationSec <= 0 || !result.width || !result.height) {
                reject(new Error('Video metadata is invalid or unsupported.'));
              } else {
                resolve(result);
              }
            };
            probe.onerror = () => reject(new Error('This video format cannot be decoded by the device browser.'));
            probe.src = url;
            probe.load();
          });
          width = metadata.width;
          height = metadata.height;
          durationSec = metadata.durationSec;
          videoIndex += 1;
        } else {
          const metadata = await new Promise<{ width: number; height: number }>((resolve, reject) => {
            const probe = new Image();
            probe.onload = () => resolve({ width: probe.naturalWidth, height: probe.naturalHeight });
            probe.onerror = () => reject(new Error('Image could not be decoded.'));
            probe.src = url;
          });
          width = metadata.width;
          height = metadata.height;
          imageIndex += 1;
        }

        newImages.push({
          id: 'user_media_' + Date.now() + '_' + index,
          name: file.name,
          url,
          index: index + 1,
          mediaType: isVideo ? 'video' : 'image',
          typeIndex: isVideo ? videoIndex : imageIndex,
          width,
          height,
          durationSec,
        });
      } catch (err: any) {
        URL.revokeObjectURL(url);
        importErrors.push(file.name + ': ' + (err?.message || 'could not be imported'));
      }
    }

    if (newImages.length > 0) {
      setImages(newImages);
      setExportResult(null);
      setErrorMessage(importErrors.length ? importErrors.join(' | ') : null);
    } else {
      setErrorMessage(importErrors.join(' | ') || 'No supported images or videos were selected.');
    }
  };

"""
app = app[:start] + handler + app[end:]

app = replace_once(app, '                accept="image/*"', '                accept="image/*,video/*"', 'mixed media picker')
app = app.replace(
    'Import photos via the Android Photo Picker. Images are mapped as Image 1, Image 2, etc.',
    'Import images and video clips. Use Image 1, Video 1, or the exact file name in your timestamp script.'
)
app = app.replace(
    "<span>{images.length === 0 ? 'Select Images' : 'Change Images'}</span>",
    "<span>{images.length === 0 ? 'Select Images & Videos' : 'Change Media'}</span>"
)
app = app.replace(
    '{images.length} images selected (Mapped as Image 1 through Image {images.length})',
    "{images.length} media selected ({images.filter((item) => item.mediaType !== 'video').length} images, {images.filter((item) => item.mediaType === 'video').length} videos)"
)
app = app.replace('title="Reset to 4 test photos"', 'title="Reset to 4 sample images"')
app = app.replace('<p className="text-sm text-slate-300 font-medium">No images selected yet</p>',
                  '<p className="text-sm text-slate-300 font-medium">No media selected yet</p>')
app = app.replace('Click "Select Images" to choose images from your device, or click "Load 4 Test Images" for immediate testing.',
                  'Click "Select Images & Videos" to choose media from your device, or load sample images for testing.')

preview_pattern = re.compile(
    r'<img\s+src=\{img\.url\}\s+alt=\{[\s\S]*?\}\s+className="w-full h-full object-cover"\s*/>'
)
preview_replacement = """{img.mediaType === 'video' ? (
                        <video
                          src={img.url}
                          muted
                          playsInline
                          preload="metadata"
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <img
                          src={img.url}
                          alt={"Image " + img.index + " - " + img.name}
                          className="w-full h-full object-cover"
                        />
                      )}"""
app, preview_count = preview_pattern.subn(preview_replacement, app, count=1)
if preview_count != 1:
    raise SystemExit('Could not update the selected-media preview to render video clips.')

app = replace_once(
    app,
    '<span className="absolute top-1.5 left-1.5 px-2 py-0.5 rounded-md bg-slate-950/80 backdrop-blur text-[11px] font-bold text-white shadow">\n                        Image {img.index}\n                      </span>',
    '<span className="absolute top-1.5 left-1.5 px-2 py-0.5 rounded-md bg-slate-950/80 backdrop-blur text-[11px] font-bold text-white shadow">\n                        {img.mediaType === "video" ? "Video " : "Image "}{img.typeIndex || img.index}\n                      </span>',
    'media preview badge'
)
app = replace_once(
    app,
    '<p className="text-[10px] text-slate-400">Label: Image {img.index}</p>',
    '<p className="text-[10px] text-slate-400">Label: {img.mediaType === "video" ? "Video " : "Image "}{img.typeIndex || img.index}</p>',
    'media preview label'
)
app = app.replace("'Script & Image Validation Issues'", "'Script & Media Validation Issues'")
app = replace_once(
    app,
    'Matched Images: <strong className="text-white">{parseResult.matchedCount} of {parseResult.segments.length}</strong>',
    'Matched Media: <strong className="text-white">{parseResult.matchedCount} of {parseResult.segments.length}</strong> <span className="text-slate-400">({parseResult.matchedImageCount} images · {parseResult.matchedVideoCount} videos)</span>',
    'validation matched count'
)
app = replace_once(
    app,
    "{idx % 2 === 0 ? 'Zoom In' : 'Zoom Out'}",
    "{getSegmentMotionLabel(seg, idx)}",
    'validation motion label'
)
motion_helper_anchor = '  // Audio trimming & timeline calculation\n'
motion_helper = """  const getSegmentMotionLabel = (segment: TimelineSegment, index: number) => {
    const media = images.find((item) => item.id === segment.matchedImageId);
    if (media?.width && media?.height && media.width / media.height < 0.8) return 'Vertical Scroll';
    return index % 2 === 0 ? 'Zoom In' : 'Zoom Out';
  };

"""
app = replace_once(app, motion_helper_anchor, motion_helper + motion_helper_anchor, 'automatic motion validation helper')
fit_badge_anchor = """                  </span>
                </div>
              ))}
"""
fit_badge = """                  </span>
                  {seg.matchedImageType === 'video' && (
                    <span className="text-[10px] px-1.5 py-0.2 rounded bg-emerald-500/15 text-emerald-300 font-medium">
                      {seg.videoFitMode === 'slowed'
                        ? 'Slowed ' + (seg.playbackRate || 1).toFixed(2) + 'x'
                        : seg.videoFitMode === 'trimmed' ? 'Trimmed' : 'Normal speed'}
                    </span>
                  )}
                </div>
              ))}
"""
app = replace_once(app, fit_badge_anchor, fit_badge, 'video fit badge')
app_path.write_text(app)
print('App patched: mixed-media selection, video previews, per-media labels, and timing validation.')

# 3) Renderer: seek video frames according to each timestamp slot and add automatic portrait scroll.
renderer_path = Path('src/utils/videoRenderer.ts')
renderer = renderer_path.read_text()

helper_anchor = '/**\n * Draws a single video frame onto the canvas:'
media_helpers = r"""type RenderableMedia = HTMLImageElement | HTMLVideoElement;

async function loadVideoElement(url: string): Promise<HTMLVideoElement> {
  return new Promise((resolve, reject) => {
    const video = document.createElement('video');
    video.preload = 'auto';
    video.muted = true;
    video.playsInline = true;
    video.onloadeddata = () => {
      video.onloadeddata = null;
      video.onerror = null;
      resolve(video);
    };
    video.onerror = () => reject(new Error('Unable to decode this video clip. Try MP4 (H.264) or WebM.'));
    video.src = url;
    video.load();
  });
}

async function seekVideoFrame(video: HTMLVideoElement, requestedTimeSec: number): Promise<void> {
  const safeEnd = Number.isFinite(video.duration)
    ? Math.max(0, video.duration - Math.min(0.02, video.duration / 10))
    : requestedTimeSec;
  const target = Math.max(0, Math.min(requestedTimeSec, safeEnd));
  if (video.readyState >= 2 && Math.abs(video.currentTime - target) < 0.002) return;

  await new Promise<void>((resolve, reject) => {
    const cleanup = () => {
      video.removeEventListener('seeked', onSeeked);
      video.removeEventListener('error', onError);
    };
    const onSeeked = () => {
      cleanup();
      resolve();
    };
    const onError = () => {
      cleanup();
      reject(new Error('Could not seek to the timestamp in this video clip.'));
    };
    video.addEventListener('seeked', onSeeked, { once: true });
    video.addEventListener('error', onError, { once: true });
    try {
      video.currentTime = target;
    } catch (error) {
      cleanup();
      reject(error);
    }
  });
}

function getRenderableDimensions(media: RenderableMedia): { width: number; height: number } {
  if ('videoWidth' in media) return { width: media.videoWidth, height: media.videoHeight };
  return { width: media.naturalWidth, height: media.naturalHeight };
}

function resolveAutomaticMotion(
  media: RenderableMedia,
  progress: number,
  segmentIndex: number
): { zoomFactor: number; verticalScrollProgress?: number } {
  const dimensions = getRenderableDimensions(media);
  const aspect = dimensions.width > 0 && dimensions.height > 0
    ? dimensions.width / dimensions.height
    : 1;
  const clamped = Math.max(0, Math.min(1, progress));
  if (aspect < 0.8) {
    // Portrait assets pan from top to bottom; a slight zoom supplies movement even at 9:16 output.
    return { zoomFactor: 1.08, verticalScrollProgress: clamped };
  }
  return { zoomFactor: calculateZoomFactor(clamped, segmentIndex) };
}

"""
renderer = replace_once(renderer, helper_anchor, media_helpers + helper_anchor, 'insert media renderer helpers')

draw_start = renderer.index('export function drawVideoFrame(')
draw_end = renderer.index('/**\n * Creates and exports actual playable MP4 video.', draw_start)
draw_func = r"""export function drawVideoFrame(
  ctx: CanvasRenderingContext2D,
  img: RenderableMedia | null,
  zoomFactor: number,
  width: number,
  height: number,
  verticalScrollProgress?: number
): void {
  ctx.fillStyle = '#0a0a0c';
  ctx.fillRect(0, 0, width, height);
  if (!img) return;

  const dimensions = getRenderableDimensions(img);
  const imgW = dimensions.width;
  const imgH = dimensions.height;
  if (!imgW || !imgH) return;

  const canvasAspect = width / height;
  const imgAspect = imgW / imgH;

  // Blurred background, preserved for both still images and moving clips.
  ctx.save();
  const bgScale = imgAspect > canvasAspect ? height / imgH : width / imgW;
  const bgW = imgW * bgScale * 1.15;
  const bgH = imgH * bgScale * 1.15;
  const bgX = (width - bgW) / 2;
  const bgY = (height - bgH) / 2;
  const blurPx = Math.max(16, Math.round(width * 0.04));
  ctx.filter = 'blur(' + blurPx + 'px) brightness(0.65) saturate(1.2)';
  ctx.drawImage(img, bgX, bgY, bgW, bgH);
  ctx.restore();

  ctx.save();
  ctx.fillStyle = 'rgba(0, 0, 0, 0.25)';
  ctx.fillRect(0, 0, width, height);
  ctx.restore();

  ctx.save();
  let fgScale: number;
  if (verticalScrollProgress !== undefined) {
    // Cover the canvas width; pan vertically through tall media instead of shrinking it to fit.
    fgScale = Math.max(width / imgW, height / imgH);
  } else {
    fgScale = imgAspect > canvasAspect ? width / imgW : height / imgH;
  }
  const scaledFgW = imgW * fgScale * zoomFactor;
  const scaledFgH = imgH * fgScale * zoomFactor;
  const fgX = (width - scaledFgW) / 2;
  const overflowY = Math.max(0, scaledFgH - height);
  const progress = verticalScrollProgress === undefined
    ? 0.5
    : Math.max(0, Math.min(1, verticalScrollProgress));
  const fgY = verticalScrollProgress === undefined
    ? (height - scaledFgH) / 2
    : -overflowY * progress;

  ctx.filter = 'none';
  ctx.shadowColor = 'rgba(0, 0, 0, 0.45)';
  ctx.shadowBlur = 24;
  ctx.shadowOffsetX = 0;
  ctx.shadowOffsetY = 6;
  ctx.drawImage(img, fgX, fgY, scaledFgW, scaledFgH);
  ctx.restore();
}

"""
renderer = renderer[:draw_start] + draw_func + renderer[draw_end:]

# The workflow has already inserted bounded-memory lazy loading for each renderer path.
renderer, declaration_count = re.subn(
    r'let currentImage: HTMLImageElement \| null = null;',
    'let currentImage: RenderableMedia | null = null;',
    renderer
)
if declaration_count != 2:
    raise SystemExit('Expected two lazy-render media declarations; found ' + str(declaration_count))

frame_pattern = re.compile(
    r'(?ms)^([ \t]*)let img: HTMLImageElement \| null = null;\n'
    r'\1let zoomFactor = 1\.0;\n\n'
    r'\1if \(activeSeg && activeSeg\.matchedImageId\) \{.*?\n'
    r'\1\}\n\n'
    r'\1drawVideoFrame\(ctx, img, zoomFactor, videoWidth, videoHeight\);'
)

def render_frame_replacement(match):
    indent = match.group(1)
    lines = [
        'let frameMedia: RenderableMedia | null = null;',
        'let zoomFactor = 1.0;',
        'let verticalScrollProgress: number | undefined;',
        '',
        'if (activeSeg && activeSeg.matchedImageId) {',
        '  if (activeSeg.matchedImageId !== currentImageId) {',
        '    if (currentImage) {',
        '      if ("videoWidth" in currentImage) {',
        '        currentImage.pause();',
        '        currentImage.removeAttribute("src");',
        '        currentImage.load();',
        '      } else {',
        '        currentImage.onload = null;',
        '        currentImage.onerror = null;',
        '        currentImage.removeAttribute("src");',
        '      }',
        '    }',
        '    currentImage = null;',
        '    currentImageId = activeSeg.matchedImageId;',
        '    const mediaData = images.find((item) => item.id === currentImageId);',
        '    if (!mediaData) throw new Error("The media item for this timestamp is missing.");',
        '    onProgress?.({',
        '      currentSec: tSec,',
        '      totalSec: totalDurationSec,',
        '      percentage: Math.round(5 + (frameIdx / totalFrames) * 85),',
        '      currentFrame: frameIdx,',
        '      totalFrames,',
        '      status: "Loading " + (mediaData.mediaType === "video" ? "video " : "image ") + mediaData.name + "...",',
        '    });',
        '    try {',
        '      currentImage = mediaData.mediaType === "video"',
        '        ? await loadVideoElement(mediaData.url)',
        '        : await loadImage(mediaData.url);',
        '    } catch (error) {',
        '      currentImageId = null;',
        '      throw new Error("Unable to load media " + mediaData.name + ": " + String((error as any)?.message || error));',
        '    }',
        '  }',
        '  frameMedia = currentImage;',
        '  const segmentProgress = (tSec - activeSeg.startSec) / Math.max(0.01, activeSeg.durationSec);',
        '  if (frameMedia && "videoWidth" in frameMedia) {',
        '    const rate = activeSeg.playbackRate || 1;',
        '    const targetSourceTime = Math.max(0, (tSec - activeSeg.startSec) * rate);',
        '    await seekVideoFrame(frameMedia, targetSourceTime);',
        '  }',
        '  if (frameMedia) {',
        '    const motion = resolveAutomaticMotion(frameMedia, segmentProgress, segIndex);',
        '    zoomFactor = motion.zoomFactor;',
        '    verticalScrollProgress = motion.verticalScrollProgress;',
        '  }',
        '}',
        '',
        'drawVideoFrame(ctx, frameMedia, zoomFactor, videoWidth, videoHeight, verticalScrollProgress);',
    ]
    return '\n'.join(indent + line if line else '' for line in lines)

renderer, frame_count = frame_pattern.subn(render_frame_replacement, renderer)
if frame_count != 2:
    raise SystemExit('Expected to patch both WebCodecs and MediaRecorder frame loops; patched ' + str(frame_count))

renderer_path.write_text(renderer)
print('Renderer patched: image/video frame seeking, trim/slow timing, Ken Burns zoom, and portrait vertical scroll.')
