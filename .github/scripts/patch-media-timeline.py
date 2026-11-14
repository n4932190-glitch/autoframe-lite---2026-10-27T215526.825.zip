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
