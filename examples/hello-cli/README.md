# hello-cli: a sample project for afk-build

A spec and a plan for a tiny greeter, with two slices. Use it to watch afk-build work before you start your own product.

```bash
cp -R examples/hello-cli ~/hello-cli && cd ~/hello-cli
git init -q && git add README.md .gitignore && git commit -qm "Initial commit"
claude            # then type: /afk-build:start   (it creates the project files)
./afk --only M0-1 # one slice, while you watch (a few minutes)
./afk             # the rest: M0-2 and the milestone gate
```

Afterwards, `git log autorun/M0` shows one commit per slice, and `autorun/REPORT.md` has the summary.
