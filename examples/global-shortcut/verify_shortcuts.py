"""Extend the generated frontend checks with a query in the calling document."""

from app import verify_roundtrip


def verify(host):
    checks = verify_roundtrip(host)
    main = host.windows["main"]
    registered = main.run("""await (async () => {
        for (let attempt = 0; attempt < 50; attempt++) {
            const result = await window.serpens.invoke("shortcuts.is_registered", {action: "restore"});
            if (result.registered) return true;
            await new Promise(resolve => setTimeout(resolve, 30));
        }
        return false;
    })()""")
    if not registered:
        raise RuntimeError("The example could not register restore. Check permissions and key conflicts.")
    return {**checks, "shortcut": "registered"}
