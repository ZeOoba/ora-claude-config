# /ram

Show current Claude RAM usage. Safe and inline — does NOT quit anything.

## Action
Run exactly this one Bash command and report its one-line output to the user verbatim:

```
powershell -Command "ram"
```

If you want more detail, note that the machine has 32 GB with a ~24 GB working ceiling, and remind the user that `/handoff` or `/heavy` frees ~1.3 GB by moving to a lean CLI session.
