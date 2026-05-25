/**
 * auth.ts
 *
 * Provides authentication state management for the Docroot UI.
 *
 * Supports two modes:
 *  1. **OIDC** — when ``/oidc-config.json`` provides
 *     ``issuer`` and ``client_id``, the frontend uses
 *     ``oidc-client-ts`` to perform an authorization-code + PKCE
 *     flow via a full browser redirect.  Silent renewal runs
 *     automatically in the background via a dedicated
 *     ``/oidc-silent`` page.
 *  2. **Manual token** — the user pastes a raw JWT directly
 *     (kept for local development and CLI use).
 *
 * The active OIDC ``UserManager`` is lazily initialised after the
 * OIDC configuration is fetched from ``/oidc-config.json``, a
 * static file materialised by the nginx container on startup.
 */

import { type User, UserManager, type UserManagerSettings } from 'oidc-client-ts'
import { ref } from 'vue'
import { api } from './api'

interface OidcConfig {
  issuer: string | null
  client_id: string | null
}

const STORAGE_KEY = 'docroot_token'

export const token = ref<string | null>(localStorage.getItem(STORAGE_KEY))

/**
 * ``true`` when the server has OIDC configured.  Reactive so that
 * components can conditionally render OIDC controls.
 */
export const oidcEnabled = ref(false)

/**
 * The resolved OIDC ``User`` object from oidc-client-ts, or
 * ``null`` when not logged in via OIDC.  Reactive.
 */
export const currentUser = ref<User | null>(null)

// On module load, sync an existing token to the session cookie so
// that iframe navigations work after a page refresh.
// Skip if the token is already expired to avoid unnecessary backend
// calls on startup with stale credentials.
if (token.value) {
  if (isTokenExpired(token.value)) {
    localStorage.removeItem(STORAGE_KEY)
    token.value = null
  } else {
    api.createSession(token.value).catch(() => undefined)
  }
}

/**
 * Lazily-created OIDC UserManager.  ``null`` when OIDC is not
 * configured on the server.
 */
let _userManager: UserManager | null = null

/**
 * Return the current OIDC UserManager, or null when not configured.
 *
 * @returns The singleton UserManager instance or null.
 */
export function getUserManager(): UserManager | null {
  return _userManager
}

/**
 * Parse a JWT and return its decoded payload, or null on error.
 */
function parseJwtPayload(jwt: string): Record<string, unknown> | null {
  try {
    const parts = jwt.split('.')
    if (parts.length !== 3) {
      return null
    }
    // JWTs use base64url; convert to standard base64 before decoding
    const b64 = (parts[1] as string).replace(/-/g, '+').replace(/_/g, '/')
    return JSON.parse(atob(b64)) as Record<string, unknown>
  } catch {
    return null
  }
}

/**
 * Return true when the JWT ``exp`` claim is in the past.
 *
 * Tokens without an ``exp`` claim are considered non-expired so
 * that manually-issued development tokens continue to work.
 *
 * @param jwt - Encoded JWT string.
 * @returns True when the token has a numeric ``exp`` in the past.
 */
function isTokenExpired(jwt: string): boolean {
  const payload = parseJwtPayload(jwt)
  if (!payload) {
    return true
  }
  const exp = payload.exp
  if (typeof exp !== 'number') {
    return false
  }
  return Date.now() / 1000 >= exp
}

/**
 * Apply a new token value to reactive state and the session cookie.
 * Passing ``null`` clears the token and invalidates the session.
 */
function applyToken(t: string | null): void {
  token.value = t
  if (t === null) {
    localStorage.removeItem(STORAGE_KEY)
    api.deleteSession().catch(() => undefined)
  } else {
    localStorage.setItem(STORAGE_KEY, t)
    // Exchange the bearer token for an HttpOnly session cookie so
    // that iframe navigations can also be authenticated.
    api.createSession(t).catch(() => undefined)
  }
}

/**
 * Initialise the OIDC UserManager from the static config file.
 *
 * Called once during application start-up (and again inside the
 * silent-renew iframe).  Fetches ``/oidc-config.json``, which is
 * materialised by the nginx container at startup from
 * ``OIDC_ISSUER`` and ``OIDC_CLIENT_ID`` environment variables.
 * Sets up the UserManager and event handlers but does **not**
 * attempt a silent login — call ``trySigninSilent()`` separately
 * from the main page context.
 *
 * @returns Resolved UserManager, or null when OIDC is disabled.
 */
export async function initOidc(): Promise<UserManager | null> {
  try {
    const res = await fetch('/oidc-config.json')
    if (!res.ok) {
      return null
    }
    const cfg = (await res.json()) as OidcConfig
    if (!cfg.issuer || !cfg.client_id) {
      return null
    }
    oidcEnabled.value = true
    const origin = window.location.origin
    const settings: UserManagerSettings = {
      authority: cfg.issuer,
      client_id: cfg.client_id,
      redirect_uri: `${origin}/oidc-callback`,
      silent_redirect_uri: `${origin}/oidc-silent`,
      response_type: 'code',
      scope: 'openid profile email',
      post_logout_redirect_uri: origin,
      automaticSilentRenew: true,
    }
    _userManager = new UserManager(settings)

    // Keep reactive state in sync with UserManager lifecycle events.
    _userManager.events.addUserLoaded((user) => {
      applyToken(user.access_token)
      currentUser.value = user
    })
    _userManager.events.addUserUnloaded(() => {
      applyToken(null)
      currentUser.value = null
    })
    _userManager.events.addUserSignedOut(() => {
      applyToken(null)
      currentUser.value = null
    })
    _userManager.events.addSilentRenewError(() => {
      // Token could not be renewed silently; reset to unauthenticated.
      applyToken(null)
      currentUser.value = null
    })

    return _userManager
  } catch {
    return null
  }
}

/**
 * Attempt a transparent silent login using an existing SSO session.
 *
 * Must be called **only from the main page context** — never from
 * inside the silent-renew iframe (``/oidc-silent``).  Calling it
 * inside the iframe would spawn a new iframe, creating an infinite
 * loop.  ``initOidc()`` must have been called first.
 *
 * State is updated via the ``addUserLoaded`` event handler when
 * the silent login succeeds.  When silent login fails and a stale
 * token remains in storage, it is cleared to prevent expired
 * bearer tokens from being sent on subsequent requests.
 */
export async function trySigninSilent(): Promise<void> {
  if (!_userManager) {
    return
  }
  try {
    await _userManager.signinSilent()
  } catch {
    // No existing SSO session.  Clear any expired token to avoid
    // sending stale bearer credentials to the backend.
    if (token.value && isTokenExpired(token.value)) {
      applyToken(null)
    }
  }
}

/**
 * Trigger an OIDC authorization-code redirect.
 *
 * Redirects the browser to the configured identity provider.
 * ``initOidc`` must have been called first.
 *
 * @param returnTo - Optional path to restore after the callback
 *   completes.  Stored as OIDC state and read by
 *   ``completeOidcCallback``.
 */
export async function loginWithOidc(
  returnTo?: string,
): Promise<void> {
  if (_userManager) {
    const args = returnTo ? { state: { returnTo } } : undefined
    await _userManager.signinRedirect(args)
  }
}

/**
 * Ensure a valid, non-expired access token is present.
 *
 * Designed to be called when the browser tab regains focus
 * after a potentially long idle period.  The function checks
 * whether the current token is absent or expired and, when
 * OIDC is configured:
 *
 * 1. Attempts a silent token renewal via the IDP.
 * 2. If silent renewal fails, triggers a full
 *    authorization-code redirect so the user can
 *    re-authenticate, then returns to ``returnTo``.
 *
 * The function is a no-op when:
 * - The token is still valid, or
 * - OIDC is not configured (manual-token mode).
 *
 * @param returnTo - URL path to restore after a full
 *   redirect; defaults to the current
 *   ``window.location.pathname``.
 */
export async function ensureValidToken(
  returnTo?: string,
): Promise<void> {
  const valid = token.value && !isTokenExpired(token.value)
  if (valid) {
    return
  }
  if (!_userManager) {
    return
  }
  try {
    await _userManager.signinSilent()
    // addUserLoaded event updates token.value on success.
    return
  } catch {
    // Silent renewal failed; fall through to a full redirect.
  }
  const target = returnTo ?? window.location.pathname
  await _userManager.signinRedirect({ state: { returnTo: target } })
}

/**
 * Complete the OIDC callback flow.
 *
 * Must be called on the redirect callback page.  Exchanges the
 * authorization code for tokens, updates reactive state, and
 * creates the session cookie.
 *
 * @returns An object with the ``sub`` claim and an optional
 *   ``returnTo`` path extracted from OIDC state (set by
 *   ``loginWithOidc`` or ``ensureValidToken``).
 */
export async function completeOidcCallback(): Promise<{
  sub: string
  returnTo?: string
}> {
  if (!_userManager) {
    throw new Error('OIDC not initialised')
  }
  const user = await _userManager.signinRedirectCallback()
  // State (token + currentUser) is updated via the addUserLoaded event.
  const st = user.state
  const returnTo =
    st !== null &&
    typeof st === 'object' &&
    'returnTo' in (st as object) &&
    typeof (st as { returnTo?: unknown }).returnTo === 'string'
      ? (st as { returnTo: string }).returnTo
      : undefined
  return { sub: user.profile.sub, returnTo }
}

/**
 * Log the user out.
 *
 * For OIDC sessions, removes the local user and clears the token.
 * For manual tokens, simply clears the stored value.
 */
export async function logout(): Promise<void> {
  if (_userManager) {
    await _userManager.removeUser()
  }
  applyToken(null)
  currentUser.value = null
}

export function setToken(t: string | null): void {
  applyToken(t)
}

/**
 * Return whether the user is currently authenticated.
 *
 * @returns True when a token is stored in memory.
 */
export function isAuthenticated(): boolean {
  return token.value !== null
}

/**
 * Return the ``sub`` claim of the current JWT, or null.
 *
 * @returns Subject string or null when no token is present.
 */
export function getSubject(): string | null {
  if (!token.value) {
    return null
  }
  const payload = parseJwtPayload(token.value)
  if (!payload) {
    return null
  }
  return typeof payload.sub === 'string' ? payload.sub : null
}

/**
 * Return the display name for the currently authenticated user.
 *
 * For OIDC sessions the OIDC id-token profile is used.
 * For manually-set tokens the JWT payload is decoded.
 * Claim priority: ``name`` → ``preferred_username`` → ``email``
 * → ``sub``.  Returns ``null`` when not authenticated.
 */
export function getDisplayName(): string | null {
  const PROFILE_CLAIMS = ['name', 'preferred_username', 'email', 'sub'] as const
  if (currentUser.value) {
    const p = currentUser.value.profile
    for (const claim of PROFILE_CLAIMS) {
      const v = p[claim]
      if (typeof v === 'string' && v) {
        return v
      }
    }
    return null
  }
  if (!token.value) {
    return null
  }
  const payload = parseJwtPayload(token.value)
  if (!payload) {
    return null
  }
  for (const claim of PROFILE_CLAIMS) {
    if (typeof payload[claim] === 'string' && payload[claim]) {
      return payload[claim] as string
    }
  }
  return null
}

/**
 * Return the avatar URL for the currently authenticated user, or
 * null when no ``picture`` claim is present.
 */
export function getAvatarUrl(): string | null {
  if (currentUser.value) {
    const pic = currentUser.value.profile.picture
    return typeof pic === 'string' ? pic : null
  }
  if (!token.value) {
    return null
  }
  const payload = parseJwtPayload(token.value)
  if (!payload) {
    return null
  }
  return typeof payload.picture === 'string' ? payload.picture : null
}
