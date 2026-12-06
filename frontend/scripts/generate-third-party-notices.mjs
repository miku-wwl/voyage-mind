import { createHash } from 'node:crypto'
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { dirname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const scriptDirectory = dirname(fileURLToPath(import.meta.url))

const overrideFor = (name, license) => {
  if (license === 'MIT' && name.startsWith('@radix-ui/')) {
    return '../third-party-license-overrides/radix-primitives.txt'
  }
  if (license === 'MIT' && name === '@rolldown/binding-win32-x64-msvc') {
    return '../third-party-license-overrides/rolldown.txt'
  }
  if (license === 'MIT' && name === 'input-otp') {
    return '../third-party-license-overrides/input-otp.txt'
  }
  if (license === 'MIT' && name === 'react-remove-scroll-bar') {
    return '../third-party-license-overrides/react-remove-scroll-bar.txt'
  }
  return undefined
}

const readPackageManifest = (packagePath) => {
  const manifestPath = join(packagePath, 'package.json')
  return existsSync(manifestPath) ? JSON.parse(readFileSync(manifestPath, 'utf8')) : {}
}

const packageLicenseFiles = (packagePath) => {
  const files = []
  const visit = (directory, depth) => {
    if (depth > 4 || !existsSync(directory)) return
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const filePath = join(directory, entry.name)
      if (entry.isFile() && /^(LICENSE|LICENCE|COPYING|NOTICE)(?:[._-]|$)/i.test(entry.name)) {
        files.push(filePath)
      } else if (entry.isDirectory() && entry.name !== 'node_modules') {
        visit(filePath, depth + 1)
      }
    }
  }
  visit(packagePath, 0)
  return files.sort()
}

const normalizeRepository = (repository) => {
  const value = typeof repository === 'string' ? repository : repository?.url
  return value?.replace(/^git\+/, '').replace(/^git:/, 'https:').replace(/\.git$/, '')
}

let serializedInventory = ''
for await (const chunk of process.stdin) serializedInventory += chunk
const inventory = JSON.parse(serializedInventory)
const packagesByIdentity = new Map()

for (const [groupLicense, entries] of Object.entries(inventory)) {
  if (!Array.isArray(entries)) continue
  for (const entry of entries) {
    for (const packagePath of entry.paths ?? []) {
      const manifest = readPackageManifest(packagePath)
      const name = entry.name ?? manifest.name
      const version = manifest.version ?? entry.versions?.[0] ?? 'unknown'
      const license = entry.license ?? manifest.license ?? groupLicense
      if (!name || !license || /^(unknown|unlicensed|none)$/i.test(String(license))) {
        throw new Error(`Missing or unrecognized production license metadata: ${name ?? packagePath}`)
      }

      const identity = `${name}@${version}`
      if (packagesByIdentity.has(identity)) continue

      let licenseFiles = packageLicenseFiles(packagePath)
      let overridePath
      if (licenseFiles.length === 0) {
        const override = overrideFor(name, String(license))
        if (override) {
          overridePath = resolve(scriptDirectory, override)
          if (!existsSync(overridePath)) throw new Error(`Missing pinned license text for ${identity}`)
          licenseFiles = [overridePath]
        }
      }

      packagesByIdentity.set(identity, {
        identity,
        name,
        version,
        license: String(license),
        author: typeof manifest.author === 'string' ? manifest.author : manifest.author?.name,
        repository: normalizeRepository(manifest.repository) ?? manifest.homepage ?? entry.homepage,
        licenseFiles,
      })
    }
  }
}

const packages = [...packagesByIdentity.values()].sort((a, b) => a.identity.localeCompare(b.identity))
const licenseTexts = new Map()
for (const item of packages) {
  item.licenseTextIds = []
  for (const path of item.licenseFiles) {
    const text = readFileSync(path, 'utf8').trim()
    if (!text) continue
    const id = createHash('sha256').update(text).digest('hex').slice(0, 16)
    const record = licenseTexts.get(id) ?? { id, text, packages: new Set(), files: new Set() }
    record.packages.add(item.identity)
    record.files.add(relative(process.cwd(), path).split(sep).join('/'))
    licenseTexts.set(id, record)
    item.licenseTextIds.push(id)
  }
}

const lines = [
  'VoyageMind — Third-Party Notices',
  '=================================',
  '',
  'This file is generated from the installed pnpm production dependency inventory during the frontend build.',
  'It records declared license identifiers and includes the license texts shipped with package archives or the',
  'pinned upstream notice files listed below. A package whose archive omitted its own license text is explicitly',
  'marked as such; its source repository is provided for verification.',
  '',
  `Production package/version entries: ${packages.length}`,
  '',
  'PACKAGE INVENTORY',
  '-----------------',
]

for (const item of packages) {
  lines.push(`- ${item.identity} — ${item.license}`)
  if (item.author) lines.push(`  Author: ${item.author}`)
  if (item.repository) lines.push(`  Source: ${item.repository}`)
  if (item.licenseTextIds.length === 0) {
    lines.push('  License text: not included in the installed package archive or configured upstream overrides.')
  } else {
    lines.push(`  License text reference(s): ${item.licenseTextIds.map((id) => `TEXT-${id}`).join(', ')}`)
  }
}

lines.push('', 'LICENSE TEXTS', '-------------')
for (const record of [...licenseTexts.values()].sort((a, b) => a.id.localeCompare(b.id))) {
  lines.push('', `TEXT-${record.id}`, `Applies to: ${[...record.packages].sort().join(', ')}`)
  lines.push(`Collected from: ${[...record.files].sort().join(', ')}`, '', record.text, '')
}

const missingTexts = packages.filter((item) => item.licenseTextIds.length === 0)
if (missingTexts.length) {
  lines.push('', 'PACKAGE METADATA WITHOUT A LICENSE TEXT FILE', '--------------------------------------------')
  lines.push('These package archives declare the SPDX license shown above but do not provide a named license text file:')
  for (const item of missingTexts) lines.push(`- ${item.identity} — ${item.license} — ${item.repository ?? 'source URL unavailable'}`)
  lines.push('')
}

const outputPath = resolve('dist', 'THIRD_PARTY_NOTICES.txt')
if (!existsSync(resolve('dist', 'index.html'))) throw new Error('Run this generator after the Vite build.')
writeFileSync(outputPath, `${lines.join('\n')}\n`, 'utf8')
console.log(
  `Generated ${outputPath} for ${packages.length} production package versions; ` +
    `${missingTexts.length} package versions have license metadata without a text file.`,
)
