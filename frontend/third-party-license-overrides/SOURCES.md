# Upstream License Text Sources

These files supply named upstream license texts when an npm production dependency archive omitted a `LICENSE` file. The
frontend build maps each file to the package entries named in `scripts/generate-third-party-notices.mjs`.

| Override | Package versions | Upstream source |
| --- | --- | --- |
| `radix-primitives.txt` | The installed `@radix-ui/*` packages that omit a bundled license text | [`radix-ui/primitives` at `fcef0668a5c827e5a4baac405474d75680f9a4eb`](https://github.com/radix-ui/primitives/blob/fcef0668a5c827e5a4baac405474d75680f9a4eb/LICENSE); npm metadata reports this commit for `@radix-ui/number@1.1.1`. |
| `rolldown.txt` | `@rolldown/binding-win32-x64-msvc@1.1.8` | [`rolldown/rolldown` at `7b3948a52a23d193513b81cf535a8d8c409827aa`](https://github.com/rolldown/rolldown/blob/7b3948a52a23d193513b81cf535a8d8c409827aa/LICENSE), the package's published `gitHead`. |
| `input-otp.txt` | `input-otp@1.4.2` | [`guilhermerodz/input-otp` at `81ccdb48c010d800b24942aa231909f0c971b1ca`](https://github.com/guilhermerodz/input-otp/blob/81ccdb48c010d800b24942aa231909f0c971b1ca/LICENSE), the package's published `gitHead`. |
| `react-remove-scroll-bar.txt` | `react-remove-scroll-bar@2.3.8` | [`theKashey/react-remove-scroll-bar` at `8ca9ba5ea52de03308fe8ced94f7b159a44d28ff`](https://github.com/theKashey/react-remove-scroll-bar/blob/8ca9ba5ea52de03308fe8ced94f7b159a44d28ff/LICENSE). The published npm archive and its `gitHead` omit a license text file; this pinned upstream tip was captured during the audit. |

`agent-base@6.0.2`, `https-proxy-agent@5.0.1`, and `murmurhash-js@1.0.0` declare MIT in their package metadata but omit a named license file from the installed npm archive and source snapshot. The generated notice lists their declared license, author where available, and source URL, and marks the missing text explicitly. No different or proprietary license identifier was found.
