// The Vite dev server's own port and the backend's, asked of `manage.py ports`.
//
// The Python servers take their ports from src/config/service_ports.py: the
// port registry in the estate edition, fixed defaults in the public one. The
// dev server asks the same code rather than typing numbers, so a reassigned
// port moves both halves at once and the shipped tree carries no estate port.
//
// No guessed fallback: when the answer cannot be had, this throws with the
// reason and the dev server does not start. A guessed port is how a proxy ends
// up talking to somebody else's server.
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')

/** Environment variable naming the Python that runs manage.py, when the repo's own venv is not it. */
export const PYTHON_ENV = 'SITE_OPS_PYTHON'

const VENV_PYTHONS = [
  path.join('venv', 'Scripts', 'python.exe'),
  path.join('venv', 'bin', 'python'),
]

export class ServerPortsUnavailable extends Error {}

/** The Python to run manage.py with: SITE_OPS_PYTHON, else this repo's venv, else `python` on PATH. */
export function repoPython({ env = process.env, root = REPO_ROOT, exists = existsSync } = {}) {
  if (env[PYTHON_ENV]) return env[PYTHON_ENV]
  const venv = VENV_PYTHONS.map((relative) => path.join(root, relative)).find((candidate) => exists(candidate))
  return venv ?? 'python'
}

function portFrom(answer, server) {
  const port = answer?.[server]
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new ServerPortsUnavailable(`manage.py ports gave no usable ${server} port: ${JSON.stringify(answer)}`)
  }
  return port
}

/** `{ backend, devServer }` for the edition running; throws ServerPortsUnavailable with the reason. */
export function serverPorts({ run = execFileSync, root = REPO_ROOT, python = repoPython({ root }) } = {}) {
  let stdout
  try {
    stdout = run(python, ['manage.py', 'ports'], { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })
  } catch (error) {
    const reason = String(error.stderr ?? '').trim() || error.message
    throw new ServerPortsUnavailable(
      `Could not ask Site Ops for its ports (${python} manage.py ports): ${reason}. ` +
        `Set ${PYTHON_ENV} to the Python that runs Site Ops if it is not this repository's venv.`,
      { cause: error },
    )
  }
  let answer
  try {
    answer = JSON.parse(stdout)
  } catch (error) {
    throw new ServerPortsUnavailable(`manage.py ports did not print JSON: ${stdout.trim()}`, { cause: error })
  }
  return { backend: portFrom(answer, 'backend'), devServer: portFrom(answer, 'dev-server') }
}
