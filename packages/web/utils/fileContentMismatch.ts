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

const contains = (bytes: Uint8Array, signature: number[]): boolean => {
  for (let offset = 0; offset <= bytes.length - signature.length; offset++) {
    if (startsWith(bytes, signature, offset)) return true
  }
  return false
}

const asciiText = (bytes: Uint8Array): string => new TextDecoder('latin1').decode(bytes)

const ZIP_LOCAL_HEADER_SIGNATURE = [0x50, 0x4B, 0x03, 0x04]
const ZIP_NAME_LENGTH_OFFSET = 26
const ZIP_NAME_OFFSET = 30

const OFFICE_KIND_BY_PART_FOLDER: [string, FileContentKind][] = [
  ['word/', 'word'],
  ['xl/', 'excel'],
  ['ppt/', 'powerpoint'],
]

const zipEntryNameAt = (bytes: Uint8Array, offset: number): string => {
  const nameStart = offset + ZIP_NAME_OFFSET
  const nameLength = new DataView(bytes.buffer, bytes.byteOffset).getUint16(offset + ZIP_NAME_LENGTH_OFFSET, true)
  return asciiText(bytes.subarray(nameStart, nameStart + nameLength))
}

const officeKindOfEntry = (name: string): FileContentKind | null =>
  OFFICE_KIND_BY_PART_FOLDER.find(([folder]) => name.startsWith(folder))?.[1] ?? null

// Only the entry names in the local file headers are trusted: the part folder names also turn up by chance inside
// compressed data, so searching the raw bytes misclassifies some files. Headers are found by their signature rather
// than by walking the sizes, because entries written with a data descriptor leave the size fields empty.
const detectOfficeKind = (bytes: Uint8Array): FileContentKind => {
  for (let offset = 0; offset <= bytes.length - ZIP_NAME_OFFSET; offset++) {
    if (!startsWith(bytes, ZIP_LOCAL_HEADER_SIGNATURE, offset)) continue
    const kind = officeKindOfEntry(zipEntryNameAt(bytes, offset))
    if (kind) return kind
  }
  return 'zip'
}

const CFB_SIGNATURE = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]
const CFB_SECTOR_SHIFT_OFFSET = 0x1E
const CFB_FIRST_DIRECTORY_SECTOR_OFFSET = 0x30
const CFB_DIRECTORY_BYTES = 16 * 1024
const ENCRYPTED_PACKAGE_STREAM_NAME = Array.from('EncryptedPackage').flatMap(character => [character.charCodeAt(0), 0])

// Office encrypts a password-protected .docx/.xlsx/.pptx into the same compound file container as a legacy .doc. Only
// the stream names in the container's directory tell them apart, and the header says where that directory starts.
const readCfbDirectory = async (file: File, header: Uint8Array): Promise<Uint8Array> => {
  const view = new DataView(header.buffer, header.byteOffset)
  const sectorSize = 2 ** view.getUint16(CFB_SECTOR_SHIFT_OFFSET, true)
  const directoryStart = (view.getUint32(CFB_FIRST_DIRECTORY_SECTOR_OFFSET, true) + 1) * sectorSize
  return new Uint8Array(await file.slice(directoryStart, directoryStart + CFB_DIRECTORY_BYTES).arrayBuffer())
}

const detectCfbKind = async (file: File, header: Uint8Array): Promise<FileContentKind> => {
  const directory = await readCfbDirectory(file, header)
  return contains(directory, ENCRYPTED_PACKAGE_STREAM_NAME) ? 'encrypted_office' : 'legacy_office'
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
const detectKind = async (file: File, bytes: Uint8Array): Promise<FileContentKind | null> => {
  const header = asciiText(bytes)
  if (header.slice(0, 1024).includes('%PDF-')) return 'pdf'
  if (startsWith(bytes, ZIP_LOCAL_HEADER_SIGNATURE)) return detectOfficeKind(bytes)
  if (startsWith(bytes, CFB_SIGNATURE)) return await detectCfbKind(file, bytes)
  if (/^\s*<(!doctype html|html)/i.test(header.slice(0, 512))) return 'html'
  return detectImageKind(bytes)
}

const matchesExpected = (expected: FileContentKind, actual: FileContentKind | null): boolean => {
  if (actual === expected) return true
  // Some Office files put their part folders beyond the bytes read; a ZIP is still the right container for them.
  return OFFICE_KINDS.has(expected) && actual === 'zip'
}

const fileExtension = (file: File): string => `.${file.name.split('.').pop()?.toLowerCase() ?? ''}`

export const findFileContentMismatch = async (file: File): Promise<FileContentMismatch | null> => {
  const extension = fileExtension(file)
  const expected = EXPECTED_KIND_BY_EXTENSION[extension]
  if (!expected) return null

  const bytes = new Uint8Array(await file.slice(0, HEADER_BYTES).arrayBuffer())
  const actual = await detectKind(file, bytes)
  return matchesExpected(expected, actual) ? null : { file, extension, expected, actual }
}
