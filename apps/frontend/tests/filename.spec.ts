import { describe, expect, it } from 'vitest'
import { guessFromFilename } from '@/filename'

describe('guessFromFilename', () => {
  it.each([
    ['ok-1.0.0-en.zip', 'semver', '1.0.0', 'en'],
    ['docs-1.2.0-rc.1-de.zip', 'semver', '1.2.0-rc.1', 'de'],
    ['main-b-en.zip', 'semver', null, 'en'],
    ['docs-2.0.0-rc.zip', 'semver', '2.0.0-rc', null],
    ['report.zip', 'semver', null, null],
    ['docs-2026.12.1_fr.zip', 'calver', '2026.12.1', 'fr'],
    ['pkg-2.0.1rc1.zip', 'pep440', '2.0.1rc1', null],
    ['docs-3-4-en.zip', String.raw`(?P<major>\d+)-(?P<minor>\d+)`, '3-4', 'en'],
    ['docs-1.0.0-en.zip', '(?P<broken', null, 'en'],
    ['docs-1.0.0-en.zip', '', null, 'en'],
  ])(
    'ensures %s with scheme "%s" gives version %s and locale %s',
    (filename, scheme, version, locale) => {
      expect(guessFromFilename(filename, scheme)).toEqual({ version, locale })
    },
  )
})
