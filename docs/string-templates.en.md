# Variable templates and application arguments

[Русская версия](string-templates.md)

The shared `ElTemplates.py` module expands `{file}`, `{url}`, `{order_id}` and any
other names supplied in a dictionary. `expandTemplate(source, values)` returns a
string; `templateArguments(source, values)` returns an application argument list.
Values are substituted once; placeholder-like text inside a value is never
expanded recursively. Unknown variables remain unchanged.

## Substitution and modifiers

A plain variable is `{order_id}`. A substitution modifier is
`{order_id:s/pattern/replacement/}`. Other separators are supported, including
`#` and backslash: `{order_id:s\a\b\}` replaces every `a` with `b`.
The separator is one non-alphanumeric character other than whitespace or braces.

Each replacement calls `re.sub(pattern, replacement, value)` without limiting
matches. Regex syntax, groups, backreferences and replacement strings follow
Python `re.sub`. Examples:

| Template | Input | Result |
|---|---|---|
| `{order_id:s/ //}` | `00 12 AB` | `0012AB` |
| `{order_id:s/\s+//}` | Number containing spaces and tabs | All whitespace sequences are removed. |
| `{order_id:s/(\d{2})/ID-\1/}` | `12-34` | `ID-12-ID-34` |
| `{file:s#\.kicad_pro$#.kicad_sch#}` | `board.kicad_pro` | `board.kicad_sch` |
| `{order_id:s/ //:s/a/b/}` | `a a 1` | `bb1` |

Modifiers run from left to right; each starts with `:s`.
Escape a separator inside a pattern or replacement with a backslash:
`{order_id:s/a\/b/x/}` replaces `a/b` with `x`. When using `\` as the separator,
write a literal occurrence as `\\`; `/` or `#` is easier for complex regexes.
Other backslashes are passed through to `re.sub`, including `\d`, `\1` and
`\g<name>`. Invalid modifier syntax, regexes and group references are reported
to the user and prevent launching the application.

`tests/test_templates.py` compares modifier results and errors directly with
`re.sub`, including the requested `s/ //` case. That modifier removes ordinary
spaces; use `\s` for tabs and other whitespace.

## Application arguments

Examples: `--project "{file}"` and `--new-window "{url}"`.
Quotes are parsed without a command shell: Linux/macOS use POSIX rules, while
Windows uses Microsoft C runtime rules. Windows path backslashes are preserved;
single quotes are literal characters, and arguments containing spaces use double
quotes. Spaces inside a modifier (`s/ //`)
do not split an argument. Inserted spaces, quotes and shell punctuation stay
inside one argument.

## Browser preferences and opening an order

Configure the following in **Setup → Shops**:

- `browser_path`: browser executable or macOS `.app` path. The application chooser
  fills this field.
- `browser_params`: argument template; the default is `{url}`. `{url}` expands to
  the completed order page URL; `{order_id}` is also available.

Both values are saved under `main` in the YAML configuration on editing completion,
application selection and dialog closure. They apply to all shops and remain
unchanged when **Add shop** clears the shop editor. Shop persistence and browser
preferences are independent.

Shop records store a category (`shop` — **Shop**, `delivery` — **Delivery**) and
`order_url`, for example `https://example.com/orders/{order_id:s/ //}`.
An unspecified category is displayed and saved as **Shop**.

**Open order page** (`order_open_cmd`) uses the selected order: the external
order number is inserted into the current shop's `order_url`, then the resulting
URL is inserted into `browser_params`. If the argument template has no `{url}`,
the URL is appended as a separate final argument. Both stages support modifiers.
On macOS, the application resolves `CFBundleExecutable` in a `.app` bundle's
`Contents/Info.plist` and launches `Contents/MacOS/<executable>` directly. This
passes the URL and CLI arguments to Chromium itself, including when the browser
is already running, instead of losing arguments through `open --args`.
The configured `.app` path need not change. For a new Chromium window, use
`--new-window "{url}"`; `{url}` alone uses the browser's normal opening behavior.
See the [official Chromium CLI instructions](https://www.chromium.org/developers/how-tos/run-chromium-with-flags/).
Executable files also launch directly. Opening a page never changes the order. A deleted shop,
missing URL, invalid template or browser launch failure is reported to the user.

## Platform-specific launch preparation

Command preparation is isolated from the purchase controller in `ElBrowserLaunch.py`.
`browserCommand(path, params, values, platform)` returns the executable and a
separate argument list. `browserCommandText` formats an INFO-log command using
the selected platform's quoting rules. No command shell runs; every platform uses
`QProcess.startDetached(program, arguments)`.

| Platform | Example `browser_path` | Launch preparation |
|---|---|---|
| macOS (`darwin`) | `/Applications/Google Chrome.app` | Read `Contents/Info.plist` and launch the executable under `Contents/MacOS`. A direct executable path is also supported. |
| Linux (`linux`) | `/usr/bin/google-chrome` or `chromium` | Launch the file or PATH command directly, without macOS mechanisms. |
| Windows (`win32`) | `C:\Program Files\Google\Chrome\Application\chrome.exe` | Launch the `.exe` directly, without `open`, `cmd.exe` or `start`. Spaces and backslashes in paths are preserved. |

Enter only the executable path/name in `browser_path`; put arguments separately
in `browser_params`. For example, `--new-window "{url}"` works with Chromium
on all three platforms. Choose the browser path for the installed operating
system. The INFO log includes `platform`, the actual command, argument list and URL.

Windows quoting: [Microsoft C runtime](https://learn.microsoft.com/en-us/cpp/c-language/parsing-c-command-line-arguments).
Process launch: [Qt QProcess](https://doc.qt.io/qt-6/qprocess.html).
