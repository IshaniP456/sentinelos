import { useState } from 'react'
import * as auth from '../services/auth.js'

// Administrator sign-in (PRD NFR01). Approve, deny, revoke and reset are
// refused by the API without a valid Cognito ID token for a member of the
// `admin` group. This dialog only obtains the token; it grants nothing itself.
export default function AdminSignIn({ open, reason, onClose, onSignedIn }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [challenge, setChallenge] = useState(null)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState(null)

  if (!open) return null

  const finish = (result) => {
    setPassword('')
    setNewPassword('')
    setChallenge(null)
    setError(null)
    onSignedIn(result.admin)
  }

  const submit = async (e) => {
    e.preventDefault()
    setWorking(true)
    setError(null)
    try {
      if (challenge) {
        finish(await auth.completeNewPassword(challenge.email, newPassword, challenge.challengeSession))
      } else {
        const result = await auth.signIn(email.trim(), password)
        if (result.challenge) setChallenge(result)
        else finish(result)
      }
    } catch (err) {
      setError(err?.payload?.error?.message || err.message)
    } finally {
      setWorking(false)
    }
  }

  const close = () => {
    setPassword('')
    setNewPassword('')
    setChallenge(null)
    setError(null)
    onClose()
  }

  const field =
    'w-full rounded-lg border border-ink-500 bg-ink-800 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-brand focus:outline-none'

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true" aria-labelledby="signin-title">
      <form className="card w-full max-w-sm" onSubmit={submit}>
        <div className="border-b border-ink-600 px-5 py-3">
          <h3 id="signin-title" className="text-sm font-bold uppercase tracking-wider text-white">
            {challenge ? 'Choose a new password' : 'Administrator sign-in'}
          </h3>
        </div>

        <div className="space-y-3 px-5 py-4 text-sm">
          <p className="text-xs text-slate-400">
            {challenge
              ? 'You signed in with a temporary password. Set your own to continue.'
              : reason || 'Approving plans, revoking the agent and resetting the demo need an administrator.'}
          </p>

          {challenge ? (
            <label className="block">
              <span className="label mb-1 block">New password</span>
              <input
                className={field}
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                minLength={12}
                required
                autoFocus
              />
              <span className="mt-1 block text-xs text-slate-500">12+ characters with upper case, lower case and a number.</span>
            </label>
          ) : (
            <>
              <label className="block">
                <span className="label mb-1 block">Email</span>
                <input
                  className={field}
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoFocus
                />
              </label>
              <label className="block">
                <span className="label mb-1 block">Password</span>
                <input
                  className={field}
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </label>
            </>
          )}

          {error && <p className="text-xs text-status-red" role="alert">{error}</p>}
        </div>

        <div className="flex justify-end gap-2 border-t border-ink-600 px-5 py-3">
          <button type="button" className="btn-ghost px-3 py-1.5 text-xs" onClick={close} disabled={working}>
            Cancel
          </button>
          <button type="submit" className="btn-primary px-3 py-1.5 text-xs" disabled={working}>
            {working ? 'Signing in…' : challenge ? 'Set password' : 'Sign in'}
          </button>
        </div>
      </form>
    </div>
  )
}
