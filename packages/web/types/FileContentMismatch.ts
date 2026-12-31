export type FileContentKind
  = | 'pdf'
    | 'word'
    | 'excel'
    | 'powerpoint'
    | 'legacy_office'
    | 'encrypted_office'
    | 'zip'
    | 'png'
    | 'jpeg'
    | 'gif'
    | 'webp'
    | 'bmp'
    | 'tiff'
    | 'html'

export interface FileContentMismatch {
  file: File
  extension: string
  expected: FileContentKind
  actual: FileContentKind | null
}
