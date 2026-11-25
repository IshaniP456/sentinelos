// Administrator sign-in against the Cognito user pool created by
// backend/api/template.yaml. No SDK: two JSON calls to the public Cognito
// endpoint over TLS.
//
// The ID token lives in memory only. It is never written to localStorage or a
// cookie, so a page reload signs the administrator out. The API never trusts
// this file: API Gateway verifies the token's signature and the Lambda checks
// the `admin` group again (backend/api/auth.py).

const CLIENT_ID = import.meta.env.VITE_COGNITO_CLIENT_ID || ''
const REGION = import.meta.env.VITE_COGNITO_REGION || 'us-east-1'

// True when the build is wired to a Cognito app client. Mock mode and local
// development against `SENTINEL_AUTH_MODE=open` leave it unset.
export const AUTH_ENABLED = Boolean(CLIENT_ID)

let session = null // { idToken, email, groups, expiresAt }
const listeners = new Set()

function notify() {
  const admin = getAdmin()
  listeners.forEach((fn) => fn(admin))
}

function authError(code, message) {
  const err = new Error(message)
  err.payload = { error: { code, message, retryable: false } }
  return err
}

function decodeClaims(jwt) {
  const part = jwt.split('.')[1]
  const b64 = part.replace(/-/g, '+').replace(/_/g, '/')
  const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
  const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0))
  return JSON.parse(new TextDecoder().decode(bytes))
}

const FRIENDLY = {
  NotAuthorizedException: 'Incorrect email or password.',
  UserNotFoundException: 'Incorrect email or password.',
  InvalidPasswordException: 'That password does not meet the policy (12+ characters, upper and lower case, a number).',
  InvalidParameterException: 'Check the email and password and try again.',
  PasswordResetRequiredException: 'This account needs a password reset. Ask whoever manages the user pool.',
  TooManyRequestsException: 'Too many attempts. Wait a minute and try again.',
  LimitExceededException: 'Too many attempts. Wait a minute and try again.',
}

async function cognito(target, body) {
  let res
  try {
    res = await fetch(`https://cognito-idp.${REGION}.amazonaws.com/`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-amz-json-1.1',
        'X-Amz-Target': `AWSCognitoIdentityProviderService.${target}`,
      },
      body: JSON.stringify(body),
    })
  } catch {
    throw authError('NETWORK_ERROR', 'Could not reach the sign-in service.')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const type = String(data.__type || '').split('#').pop()
    throw authError('SIGN_IN_FAILED', FRIENDLY[type] || data.message || 'Sign-in failed.')
  }
  return data
}

function accept(result) {
  const idToken = result?.AuthenticationResult?.IdToken
  if (!idToken) throw authError('SIGN_IN_FAILED', 'Sign-in did not return a token.')
  const claims = decodeClaims(idToken)
  session = {
    idToken,
    email: claims.email || claims['cognito:username'] || claims.sub,
    groups: claims['cognito:groups'] || [],
    expiresAt: claims.exp * 1000,
  }
  notify()
  return { admin: getAdmin() }
}

// Returns { admin } on success, or { challenge: 'NEW_PASSWORD_REQUIRED', ... }
// the first time an administrator signs in with the emailed temporary password.
export async function signIn(email, password) {
  if (!AUTH_ENABLED) throw authError('SIGN_IN_FAILED', 'Admin sign-in is not configured for this build.')
  const result = await cognito('InitiateAuth', {
    AuthFlow: 'USER_PASSWORD_AUTH',
    ClientId: CLIENT_ID,
    AuthParameters: { USERNAME: email, PASSWORD: password },
  })
  if (result.ChallengeName === 'NEW_PASSWORD_REQUIRED') {
    return { challenge: 'NEW_PASSWORD_REQUIRED', email, challengeSession: result.Session }
  }
  if (result.ChallengeName) {
    throw authError('SIGN_IN_FAILED', `This console does not support the "${result.ChallengeName}" sign-in step.`)
  }
  return accept(result)
}

export async function completeNewPassword(email, newPassword, challengeSession) {
  const result = await cognito('RespondToAuthChallenge', {
    ChallengeName: 'NEW_PASSWORD_REQUIRED',
    ClientId: CLIENT_ID,
    Session: challengeSession,
    ChallengeResponses: { USERNAME: email, NEW_PASSWORD: newPassword },
  })
  if (result.ChallengeName) {
    throw authError('SIGN_IN_FAILED', `This console does not support the "${result.ChallengeName}" sign-in step.`)
  }
  return accept(result)
}

export function signOut() {
  session = null
  notify()
}

// The token to send as `Authorization`, or null when signed out or expired.
export function getIdToken() {
  if (!session) return null
  if (Date.now() >= session.expiresAt - 30_000) {
    signOut()
    return null
  }
  return session.idToken
}

// { email, isAdmin } for display only. The backend makes the real decision.
export function getAdmin() {
  if (!session) return null
  return { email: session.email, isAdmin: session.groups.includes('admin') }
}

export function subscribe(fn) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}
