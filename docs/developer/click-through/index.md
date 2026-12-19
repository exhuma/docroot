# Click-through Runbooks

Manual test runs against a local stack, one per deployment
scenario.  Run them before a release, or after a change that
touches the scenario.

```{toctree}
:hidden:

public-docs
team-docs
navigation
manual-publishing
ci-publishing
frozen-floating
login
```

| Runbook | Requirement it checks |
|---|---|
| [Public docs](public-docs.md) | Docs are easy to reach |
| [Team docs](team-docs.md) | Sensitive docs stay in one team |
| [Navigation](navigation.md) | Flat structure, unique names |
| [Manual publishing](manual-publishing.md) | Uploads in the UI |
| [CI publishing](ci-publishing.md) | Uploads from a pipeline |
| [Frozen and floating](frozen-floating.md) | Releases and refs |
| [Login](login.md) | The OIDC login flow |

## Using a runbook

Tick a step once its **Expect** line holds; the step collapses
and the bar at the top counts your progress.  Click a ticked
step's title to look at it again.  Progress is kept in this
browser until you press **Reset**.

A step whose expectation does not hold is a finding: note it,
leave the step unticked and carry on.

## Setup

Start every runbook from an empty stack.  From the repository
root:

```bash
task stack-down -- -v   # drop the data of earlier runs
task stack-up           # no identity provider
task test-corpus        # ZIPs in deploy/dev/corpus
```

The [Login](login.md) and parts of the [CI
publishing](ci-publishing.md) runbook use `task stack-up:oidc`
instead.  The UI is at <http://localhost>.

### Users

Without an identity provider, sign in by pasting a token: click
the login button, then **Set token**.  To switch user, log out
and set the other token.

| User | Role | Token |
|---|---|---|
| alice | `docroot-editor` | `task gen-token -- --as alice` |
| bob | `docroot-reader` | `task gen-token -- --as bob` |
| carol | none | `task gen-token -- --as carol` |
| CI | `docroot-publisher` | `task gen-token -- --as ci` |

An anonymous visitor is easiest in a private browser window.

### Shell variables

Steps that use `curl` expect these in your shell:

```bash
export B=http://localhost
export C=deploy/dev/corpus
export ALICE=$(task -s gen-token -- --as alice)
export BOB=$(task -s gen-token -- --as bob)
export CAROL=$(task -s gen-token -- --as carol)
export PUBLISHER=$(task -s gen-token -- --as ci)
```

### Upload limit

nginx accepts 5 uploads per minute per client and answers 503
beyond that.  When a runbook uploads several archives in a row,
wait a few seconds between them.
