import type { AccessMatrixLevel } from '@core/sdk/client'

export type ResolveAccessLevels = (
  tenantId: string,
  permissionTemplates: string[],
) => Promise<Record<string, AccessMatrixLevel>>

// The API refuses a request naming more templates than this (MAX_PERMISSION_TEMPLATES in packages/api).
const MAX_TEMPLATES_PER_REQUEST = 100

const UNPROCESSABLE_CONTENT = 422

interface Waiter {
  resolve: (level: AccessMatrixLevel) => void
  reject: (error: unknown) => void
}

type WaitersByTemplate = Map<string, Waiter[]>

// Read from ofetch's FetchError by shape, so this module has no runtime import and its tests can load it alone.
const isRefusedAsMalformed = (error: unknown): boolean =>
  (error as { statusCode?: number } | null)?.statusCode === UNPROCESSABLE_CONTENT

const inChunks = (permissionTemplates: string[]): string[][] =>
  Array.from(
    { length: Math.ceil(permissionTemplates.length / MAX_TEMPLATES_PER_REQUEST) },
    (_, index) => permissionTemplates.slice(index * MAX_TEMPLATES_PER_REQUEST, (index + 1) * MAX_TEMPLATES_PER_REQUEST),
  )

/**
 * Collects the permission templates asked for within one task and answers them with one request per tenant, so a page
 * whose components each check their own template still costs a single call.
 */
export class AccessLevelBatcher {
  private readonly waitingByTenant = new Map<string, WaitersByTemplate>()
  private flushIsScheduled = false

  constructor(private readonly resolveAccessLevels: ResolveAccessLevels) {}

  resolve(tenantId: string, permissionTemplate: string): Promise<AccessMatrixLevel> {
    return new Promise((resolve, reject) => {
      const waitersByTemplate = this.waitingByTenant.get(tenantId) ?? new Map<string, Waiter[]>()
      this.waitingByTenant.set(tenantId, waitersByTemplate)
      waitersByTemplate.set(permissionTemplate, [...(waitersByTemplate.get(permissionTemplate) ?? []), { resolve, reject }])
      this.scheduleFlush()
    })
  }

  private scheduleFlush(): void {
    if (this.flushIsScheduled) return
    this.flushIsScheduled = true
    // A task, not a microtask: a query may await before it asks, and a microtask could run before its siblings ask.
    setTimeout(() => this.flush(), 0)
  }

  private flush(): void {
    this.flushIsScheduled = false
    const waitingByTenant = [...this.waitingByTenant]
    this.waitingByTenant.clear()
    for (const [tenantId, waitersByTemplate] of waitingByTenant) {
      for (const permissionTemplates of inChunks([...waitersByTemplate.keys()])) {
        void this.answer(tenantId, permissionTemplates, waitersByTemplate)
      }
    }
  }

  private async answer(tenantId: string, permissionTemplates: string[], waitersByTemplate: WaitersByTemplate): Promise<void> {
    try {
      const levels = await this.resolveAccessLevels(tenantId, permissionTemplates)
      for (const permissionTemplate of permissionTemplates) {
        this.settle(waitersByTemplate, permissionTemplate, levels[permissionTemplate])
      }
    }
    catch (error) {
      if (isRefusedAsMalformed(error) && permissionTemplates.length > 1) {
        // The API refuses the whole request for one malformed template. Asked one by one, only the malformed ones fail,
        // and a broken check in one component does not hide every other component on the page.
        await Promise.all(permissionTemplates.map(permissionTemplate =>
          this.answer(tenantId, [permissionTemplate], waitersByTemplate)))
        return
      }
      for (const permissionTemplate of permissionTemplates) {
        for (const waiter of waitersByTemplate.get(permissionTemplate) ?? []) waiter.reject(error)
      }
    }
  }

  private settle(waitersByTemplate: WaitersByTemplate, permissionTemplate: string, level: AccessMatrixLevel | undefined): void {
    for (const waiter of waitersByTemplate.get(permissionTemplate) ?? []) {
      if (level) waiter.resolve(level)
      else waiter.reject(new Error(`The API sent no access level for ${permissionTemplate}`))
    }
  }
}
