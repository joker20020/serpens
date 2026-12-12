from serpens import App


def create_app() -> App:
    app = App()

    @app.command("app.ping", permission="app:ping", scope="scope", params={"scope": str, "name": str})
    def ping(*, scope, name):
        return {"message": f"Hello, {name}!"}

    return app


def verify_roundtrip(host):
    """Check that the actual renderer loaded its frontend and can call Python."""
    page = host.windows["main"]
    rendered = page.run("""await (async () => {
        for (let attempt = 0; attempt < 100; attempt++) {
            const root = document.querySelector("#app, #root");
            const startup = document.querySelector("#serpens-startup");
            if (root?.textContent.trim() && window.serpens
                && startup?.hidden && getComputedStyle(startup).display === "none"
                && getComputedStyle(startup).position === "fixed"
                && startup.querySelector("img")?.naturalWidth > 0) return true;
            await new Promise(resolve => setTimeout(resolve, 20));
        }
        return false;
    })()""")
    if not rendered:
        raise RuntimeError("The starter frontend or the startup page did not finish loading")
    result = page.run('await window.serpens.invoke("app.ping", {scope: "desktop", name: "Serpens"})')
    if result != {"message": "Hello, Serpens!"}:
        raise RuntimeError("The starter did not receive the Python reply")
    denied = page.run('await window.serpens.invoke("app.ping", {scope: "other", name: "Serpens"})'
                      '.catch(error => error.message)')
    if denied != "PERMISSION_DENIED":
        raise RuntimeError("The starter did not enforce its capability scope")
    return {"rendered": True, "startup": "ready", "message": result["message"], "denied": denied}
