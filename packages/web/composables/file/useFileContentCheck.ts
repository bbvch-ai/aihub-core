import type { FileContentKind, FileContentMismatch } from '@core/types/FileContentMismatch'

// The parsers pick a reader by extension, but MinerU checks the bytes. A Word file renamed to .pdf therefore uploads
// fine and only fails later in the pipeline, where the user never sees why. Checking the leading bytes in the browser
// lets the dialog explain the problem before anything is uploaded.

const HEADER_BYTES = 256 * 1024

const EXPECTED_KIND_BY_EXTENSION: Record<string, FileContentKind> = {
  '.pdf': 'pdf',
  '.docx': 'word',
  '.dotx': 'word',
  '.docm': 'word',
  '.dotm': 'word',
  '.xlsx': 'excel',
  '.xlsm': 'excel',
  '.pptx': 'powerpoint',
  '.potx': 'powerpoint',
  '.ppsx': 'powerpoint',
  '.pptm': 'powerpoint',
  '.potm': 'powerpoint',
  '.ppsm': 'powerpoint',
  '.png': 'png',
  '.jpg': 'jpeg',
  '.jpeg': 'jpeg',
  '.gif': 'gif',
  '.webp': 'webp',
  '.bmp': 'bmp',
  '.tif': 'tiff',
  '.tiff': 'tiff',
}

const OFFICE_KINDS = new Set<FileContentKind>(['word', 'excel', 'powerpoint'])

const startsWith = (bytes: Uint8Array, signature: number[], offset = 0): boolean =>
  signature.every((byte, index) => bytes[offset + index] === byte)

const asciiText = (bytes: Uint8Array): string => new TextDecoder('latin1').decode(bytes)

// A ZIP's local file headers carry the entry names in clear text, so the Office part folders identify the format.
const detectOfficeKind = (header: string): FileContentKind => {
  if (header.includes('word/')) return 'word'
  if (header.includes('xl/')) return 'excel'
  if (header.includes('ppt/')) return 'powerpoint'
  return 'zip'
}

const detectImageKind = (bytes: Uint8Array): FileContentKind | null => {
  if (startsWith(bytes, [0x89, 0x50, 0x4E, 0x47])) return 'png'
  if (startsWith(bytes, [0xFF, 0xD8, 0xFF])) return 'jpeg'
  if (startsWith(bytes, [0x47, 0x49, 0x46, 0x38])) return 'gif'
  if (startsWith(bytes, [0x52, 0x49, 0x46, 0x46]) && startsWith(bytes, [0x57, 0x45, 0x42, 0x50], 8)) return 'webp'
  if (startsWith(bytes, [0x42, 0x4D])) return 'bmp'
  if (startsWith(bytes, [0x49, 0x49, 0x2A, 0x00]) || startsWith(bytes, [0x4D, 0x4D, 0x00, 0x2A])) return 'tiff'
  return null
}

// The PDF specification tolerates junk before the header, so it is searched for rather than anchored at byte 0.
const detectKind = (bytes: Uint8Array): FileContentKind | null => {
  const header = asciiText(bytes)
  if (header.slice(0, 1024).includes('%PDF-')) return 'pdf'
  if (startsWith(bytes, [0x50, 0x4B, 0x03, 0x04])) return detectOfficeKind(header)
  if (startsWith(bytes, [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1])) return 'legacy_office'
  if (/^\s*<(!doctype html|html)/i.test(header.slice(0, 512))) return 'html'
  return detectImageKind(bytes)
}

const matchesExpected = (expected: FileContentKind, actual: FileContentKind | null): boolean => {
  if (actual === expected) return true
  // Some Office files put their part folders beyond the bytes read; a ZIP is still the right container for them.
  return OFFICE_KINDS.has(expected) && actual === 'zip'
}

const fileExtension = (file: File): string => `.${file.name.split('.').pop()?.toLowerCase() ?? ''}`

export const useFileContentCheck = () => {
  const findContentMismatch = async (file: File): Promise<FileContentMismatch | null> => {
    const extension = fileExtension(file)
    const expected = EXPECTED_KIND_BY_EXTENSION[extension]
    if (!expected) return null

    const bytes = new Uint8Array(await file.slice(0, HEADER_BYTES).arrayBuffer())
    const actual = detectKind(bytes)
    return matchesExpected(expected, actual) ? null : { file, extension, expected, actual }
  }

  return { findContentMismatch }
}
