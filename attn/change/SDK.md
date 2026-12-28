# Writing a feature

A feature is a small program with its own page. It computes, keeps its own entries, works in the background and asks the app a few
questions. It runs in a closed box: no network, no files of the computer, no other programs, at most 768 MB and 10 seconds for a call
(30 for a step in the background). The app decides every question by the permissions the owner signed.

## Files

- `feature.json` what it is and how to check it
- `main.py` the code. Standard tools for computing only (json, re, datetime, statistics, unicodedata …), plus your own `.py` files
- `panel.html`, `panel.js`, `panel.css` its page, if it has one: the inside of the body, one script, one style sheet

```json
{"schema": "attn.feature.v1", "task": "copy it from task.json", "id": "short-name", "title": "Its name", "version": "1.0.0",
 "help": "What it does and how to use it, in plain words.", "changes": "What is new in this version.",
 "permissions": ["editions.read", "store"],
 "checks": [{"criterion": "c1", "name": "What this shows", "call": "show", "data": {}, "expect": [["rows.0.lang", "==", "en"]]}]}
```

A check may start with `"first": [{"call": …, "data": …}]` and end with `"then": {"call": …, "data": …}`; background work it starts runs
to its end before `then`. `expect` is judged on the last answer: `[path, sign, value]` with `==  !=  <  >  <=  >=  has  len  is` and
`near` (`["x", "near", [3.2, 0.05]]`). Every point of the request that a program can check needs at least one check. No checks, no pass.

## main.py

```python
def call(host, name, data):      # a question from your page. Return something JSON can hold.
    ...

def job(host, data):             # one step of background work, only if you use host.later
    ...
    return {"next": {"page": 2}, "seconds": 0}   # another step with this data; anything else ends the work

def upgrade(host, old):          # only if entries of an older version need another form. `old` is its version.
    ...
```

- One call or step is kept whole or not at all. If the program dies, the same step runs again from the same place, so nothing is lost
  or done twice. Split long work into steps of a few seconds.
- The same input has to give the same answer. The time is `host.now` (milliseconds); do not use the clock or chance.
- `host.Refused` is raised when the app says no. Raise it yourself with a plain sentence when you cannot do what was asked.
- Work that waits when a new version is opened continues with the new version: its `job` has to understand the old data.

| Ask | Permission | Answer |
|---|---|---|
| `host.editions(story=, lang=, state=, limit=)` | `editions.read` | newest version of each language: id, story, title, lang, market, state, revision, duration_ms, updated_at |
| `host.edition(id)` | `editions.read` | the same plus about, problems, `captions` [{start, end, text}] in seconds, `beats` [{id, headline, say, as_written}] |
| `host.stories(state=, limit=)` | `stories.read` | id, title, kind, state, created_at, expires_at, editions {lang: {id, state}}, facts [{text, kind, status}] |
| `host.deliveries(state=, limit=)` | `deliveries.read` | id, edition, story, lang, to, environment, state, visibility, publish_at, confirmed_at |
| `host.costs()` | `costs.read` | currency, editions {id: {estimate, actual}} in millionths |
| `host.get(key, default)`, `put`, `delete`, `keys(prefix)` | `store` | your own entries: at most 2,000, 256 KB each, 8 MB together |
| `host.later(data, seconds=0, name="")` | `jobs` | starts `job(host, data)` later, at most 31 days ahead and 20 waiting |
| `host.propose(edition, {"title": …, "beats": {"id": {"s": …}}}, reason)` | `edition.propose` | a suggestion in the inbox. Only a person can accept it. Words in {braces} are checked facts: keep them |

Times are milliseconds since 1970 in UTC. `sample.json` shows real answers.

## The page

`panel.html` is placed into a page that already has a plain style (light and dark). It runs in a frame without network, cookies or
storage. Use `app.call(name, data)`, which gives a promise and fails with a plain sentence; `app.play(edition, seconds)` shows that
edition in the app's player beside your page and jumps there; `app.say(text)` shows a short message.

- Use real buttons, labels and headings. Everything must work with the keyboard, and state must not be shown by colour alone.
- Code belongs into `panel.js`. Code in attributes (`onclick="…"`, `href="javascript:…"`) and text turned into code (`eval`) never run in the frame.
- Forms do not submit in the frame: use a button of type button.
- Nothing may point outside the app.

## Try it

`python try.py` runs your checks against `sample.json`. You may change the sample, also its time. The app repeats them in the box, breaks
off every step once, tries the feature with no data at all, hands over the entries of the version in use, and runs checks you are not shown.
