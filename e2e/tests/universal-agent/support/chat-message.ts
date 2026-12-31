import type { OwuiMessage, OwuiOutputItem, OwuiSource } from './openwebui-api'

export type ToolName =
  | 'run_command'
  | 'send_process_input'
  | 'write_file'
  | 'replace_file_content'
  | 'display_file'
  | 'read_attached_files'
  | 'search_knowledge'
  | 'list_knowledge_documents'
  | 'search_knowledge_content'
  | 'read_knowledge_document'
  | 'select_knowledge_documents'
  | 'extract_records'
  | 'search_web'

/**
 * The pipe names a tool block by the tool's label in the run's locale (`ToolEvent.label`), so a call is recognised
 * by any of the labels the agent's translations give it, or by its raw name when the label is missing.
 */
const TOOL_LABELS: Record<ToolName, string[]> = {
  run_command: ['Run Command', 'Befehl ausführen', 'Exécuter une commande', 'Esegui comando'],
  send_process_input: ['Type into Command', 'In Befehl eingeben', 'Saisir dans la commande', 'Digita nel comando'],
  write_file: ['Write File', 'Datei schreiben', 'Écrire un fichier', 'Scrivi file'],
  replace_file_content: ['Edit File', 'Datei bearbeiten', 'Modifier un fichier', 'Modifica file'],
  display_file: ['Show File', 'Datei zeigen', 'Afficher un fichier', 'Mostra file'],
  read_attached_files: [
    'Read attached files',
    'Angehängte Dateien lesen',
    'Lire les fichiers joints',
    'Leggere i file allegati',
  ],
  search_knowledge: [
    'Search our knowledge',
    'Unser Wissen durchsuchen',
    'Rechercher dans nos connaissances',
    'Cercare nella nostra conoscenza',
  ],
  list_knowledge_documents: [
    'List Knowledge Documents',
    'Wissensdokumente auflisten',
    'Lister les documents de connaissances',
    'Elenca documenti di conoscenza',
  ],
  search_knowledge_content: [
    'Search Knowledge Documents',
    'Wissensdokumente durchsuchen',
    'Chercher dans les documents de connaissances',
    'Cerca nei documenti di conoscenza',
  ],
  read_knowledge_document: [
    'Read Knowledge Document',
    'Wissensdokument lesen',
    'Lire un document de connaissances',
    'Leggi documento di conoscenza',
  ],
  select_knowledge_documents: [
    'Select Documents',
    'Dokumente auswählen',
    'Sélectionner des documents',
    'Seleziona documenti',
  ],
  extract_records: ['Extract a Table', 'Tabelle extrahieren', 'Extraire un tableau', 'Estrai una tabella'],
  search_web: ['Search the web', 'Im Web suchen', 'Rechercher sur le web', 'Cerca nel web'],
}

export const STOPPED_EARLY_NOTICE = 'I stopped looking into this before I was done'

export interface ToolCall {
  label: string
  done: boolean
  arguments: Record<string, unknown>
  result: string | undefined
}

const TOOL_BLOCK = /<details\b[^>]*\btype="tool_calls"[^>]*>/g
const GENERATED_BLOCK = /<details\b[^>]*\btype="(?:reasoning|tool_calls|code_interpreter)"[^>]*>[\s\S]*?<\/details>/g
const HTML_ENTITIES: Record<string, string> = { '&quot;': '"', '&#x27;': "'", '&#39;': "'", '&lt;': '<', '&gt;': '>' }

/** Reads what the Universal Agent did from an assistant message of the chat JSON, never from the rendered DOM. */
export class ChatMessage {
  constructor(readonly message: OwuiMessage) {}

  get id(): string {
    return this.message.id
  }

  /**
   * An answer being written, or stopped, holds its calls as blocks in the content; once it is finished the pipe moves
   * them into the output items and leaves only the text. Both are read, and a call found in the output is not counted
   * again from its block.
   */
  get toolCalls(): ToolCall[] {
    const output = this.message.output ?? []
    const finished = output.flatMap((item, index) =>
      item.type === 'function_call' ? [ChatMessage.finishedCall(item, output.slice(index + 1))] : [],
    )
    const finishedIds = new Set(output.filter((item) => item.type === 'function_call').map((item) => item.call_id))
    const blocks = [...this.message.content.matchAll(TOOL_BLOCK)]
      .map(([tag]) => tag)
      .filter((tag) => !finishedIds.has(ChatMessage.attribute(tag, 'id')))
    return [...finished, ...blocks.map((tag) => ChatMessage.toolCall(tag))]
  }

  callsOf(tool: ToolName): ToolCall[] {
    return this.toolCalls.filter((call) => TOOL_LABELS[tool].includes(call.label) || call.label === tool)
  }

  /** The answer the user reads, without the tool and reasoning blocks around it. */
  get answer(): string {
    return this.message.content.replace(GENERATED_BLOCK, '').trim()
  }

  get sources(): OwuiSource[] {
    return this.message.sources ?? []
  }

  get sourceNames(): string[] {
    return this.sources.map((source) => source.source?.name ?? '')
  }

  /** Knowledge sources carry a document id per chunk; attached files and memories do not. */
  get knowledgeSources(): OwuiSource[] {
    return this.sources.filter((source) => (source.metadata ?? []).some((chunk) => 'document_id' in chunk))
  }

  get statusDescriptions(): string[] {
    return (this.message.statusHistory ?? []).map((status) => status.description ?? '')
  }

  get errorStatuses(): string[] {
    return (this.message.statusHistory ?? []).filter((status) => status.error).map((status) => status.description ?? '')
  }

  /** Whether the answer states `value`, however the model groups its digits (1,234 / 1'234 / 1 234). */
  mentionsNumber(value: number): boolean {
    return this.answer.replace(/(\d)[\s,'’`  ](?=\d{3}\b)/g, '$1').includes(String(value))
  }

  mentions(text: string): boolean {
    return this.answer.toLowerCase().includes(text.toLowerCase())
  }

  /** The pipe marks a call that never reported a result as incomplete and puts a placeholder text in its place. */
  private static finishedCall(call: OwuiOutputItem, after: OwuiOutputItem[]): ToolCall {
    const reported = after.find((item) => item.type === 'function_call_output' && item.call_id === call.call_id)
    const done = reported !== undefined && reported.status !== 'incomplete'
    return {
      label: call.name ?? '',
      done,
      arguments: JSON.parse(call.arguments || '{}') as Record<string, unknown>,
      result: done ? (reported.output ?? []).map((part) => part.text ?? '').join('') : undefined,
    }
  }

  private static toolCall(tag: string): ToolCall {
    const result = ChatMessage.attribute(tag, 'result')
    return {
      label: ChatMessage.attribute(tag, 'name') ?? '',
      done: ChatMessage.attribute(tag, 'done') === 'true',
      arguments: JSON.parse(ChatMessage.attribute(tag, 'arguments') ?? '{}') as Record<string, unknown>,
      result: result === undefined ? undefined : (JSON.parse(result) as string),
    }
  }

  private static attribute(tag: string, name: string): string | undefined {
    const match = new RegExp(`\\b${name}="([^"]*)"`).exec(tag)
    return match ? ChatMessage.unescape(match[1]) : undefined
  }

  private static unescape(text: string): string {
    return text.replace(/&(?:quot|#x27|#39|lt|gt);/g, (entity) => HTML_ENTITIES[entity]).replace(/&amp;/g, '&')
  }
}
