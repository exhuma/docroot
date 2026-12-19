/**
 * Guess an upload's version and locale from its file name.
 *
 * The upload dialog pre-fills its fields with the guess; a part it
 * cannot find stays null and the field is left as it is.
 */

/** What a file name revealed; null where nothing matched. */
export interface FilenameGuess {
  version: string | null
  locale: string | null
}

/**
 * Patterns that find a version inside a file name, per scheme.
 *
 * They are looser than the schemes themselves: they only need to
 * find the version, not validate it.
 */
const SCHEME_PATTERNS: Record<string, string> = {
  semver: String.raw`\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?`,
  calver: String.raw`\d{4}\.\d{1,2}(?:\.\d{1,2})?(?:\.\d+)?`,
  pep440: String.raw`\d+(?:\.\d+)+(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?`,
}

/** Separators between the parts of a file name. */
const SEP = '[-_.]'

const languageNames = new Intl.DisplayNames(['en'], { type: 'language' })

/** Tell whether a two-letter code names a language (`en`, not `rc`). */
function isLanguage(code: string): boolean {
  try {
    return languageNames.of(code) !== code
  } catch {
    return false
  }
}

/**
 * Turn a versioning scheme into a search pattern, or null.
 *
 * A custom scheme is a Python regex: its named groups are converted
 * to JavaScript syntax and its anchors dropped, so it is searched for
 * inside the name.  A pattern JavaScript cannot compile gives null.
 */
function versionPattern(scheme: string): RegExp | null {
  if (!scheme) return null
  const source =
    SCHEME_PATTERNS[scheme] ?? scheme.replace(/\(\?P</g, '(?<').replace(/^\^/, '').replace(/\$$/, '')
  try {
    return new RegExp(String.raw`(?<![\d.])(?:${source})`)
  } catch {
    return null
  }
}

/**
 * Guess version and locale from *filename* for a project using *scheme*.
 *
 * The locale is the last part of the name that is a two-letter
 * language code, such as the `en` in `docs-1.2.0-en.zip`.  It is
 * removed before the version is searched, so that `1.2.0-en` is not
 * taken as a pre-release.
 */
export function guessFromFilename(filename: string, scheme: string): FilenameGuess {
  let stem = filename.replace(/\.zip$/i, '')
  let locale: string | null = null
  let last: RegExpExecArray | undefined
  for (const m of stem.matchAll(new RegExp(`(^|${SEP})([a-z]{2})(?=$|${SEP})`, 'g'))) {
    if (isLanguage(m[2] ?? '')) last = m
  }
  if (last?.index !== undefined) {
    locale = last[2] ?? null
    stem = stem.slice(0, last.index) + stem.slice(last.index + last[0].length)
  }
  const match = versionPattern(scheme)?.exec(stem)
  return { version: match ? match[0] : null, locale }
}
