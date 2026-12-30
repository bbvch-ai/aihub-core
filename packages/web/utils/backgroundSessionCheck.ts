// A page with an SSO iframe renders while middleware/auth.global.ts checks the session, so the iframe loads in
// parallel. Its loading overlay waits on this check to show that the user is signed in. The check never rejects:
// an ended session re-runs the route guard, which leaves the page for a top-level login.
let latestCheck: Promise<void> = Promise.resolve()

export const trackBackgroundSessionCheck = (check: Promise<void>): void => {
  latestCheck = check
}

export const backgroundSessionCheck = (): Promise<void> => latestCheck
