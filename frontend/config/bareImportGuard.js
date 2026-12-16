// Fails a build whose output still holds a bare module import.
//
// A browser resolves only relative, absolute and URL specifiers. When a package
// was never installed, Vite can leave `import "@fontsource/outfit/latin-300.css"`
// in the bundle instead of failing, and the served dashboard is blank
// (12/09/2026: the main checkout was built before `npm ci` had
// installed @fontsource). This guard turns that into a failed build.

const STATIC_IMPORT = /(?:^|[;\s}])(?:import|export)\s*(?:[^'"();]*?from\s*)?["']([^"']+)["']/g
const DYNAMIC_IMPORT = /\bimport\(\s*["']([^"']+)["']\s*\)/g
const CSS_IMPORT = /@import\s+(?:url\(\s*)?["']?([^"')\s;]+)/g

/** True for a specifier a browser can resolve on its own. */
export function isResolvable(specifier) {
  return /^(\.{0,2}\/|[a-z][a-z0-9+.-]*:)/i.test(specifier)
}

/** Every bare specifier imported by one emitted file's source. */
export function bareImports(source, fileName = '') {
  const pattern = fileName.endsWith('.css') ? [CSS_IMPORT] : [STATIC_IMPORT, DYNAMIC_IMPORT]
  const found = new Set()
  for (const re of pattern) {
    for (const match of source.matchAll(re)) {
      if (!isResolvable(match[1])) found.add(match[1])
    }
  }
  return [...found]
}

/** The message for a bundle's findings, or null when it is clean. */
export function bareImportReport(files) {
  const lines = []
  for (const [name, source] of Object.entries(files)) {
    for (const spec of bareImports(source, name)) lines.push(`  ${name}: ${spec}`)
  }
  if (!lines.length) return null
  return (
    'The bundle holds module specifiers a browser cannot resolve, so the page would render blank.\n' +
    'A package is probably not installed: run `npm ci` in frontend/ and build again.\n' +
    lines.join('\n')
  )
}

/** Vite plugin: throws from generateBundle when any emitted JS or CSS has a bare import. */
export function bareImportGuard() {
  return {
    name: 'site-ops-bare-import-guard',
    apply: 'build',
    generateBundle(_options, bundle) {
      const files = {}
      for (const [name, item] of Object.entries(bundle)) {
        if (item.type === 'chunk') files[name] = item.code
        else if (name.endsWith('.css')) files[name] = String(item.source)
      }
      const report = bareImportReport(files)
      if (report) this.error(report)
    },
  }
}
