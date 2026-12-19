import { Component, type ReactNode } from "react";

/** Shows what broke instead of leaving a blank page when a render throws. */
export default class Crash extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error) { console.error("Shaadi Seating crashed:", error); }
  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className="load-error" role="alert">
        <p>Something broke while drawing this page. Reload to try again.</p>
        <pre style={{ whiteSpace: "pre-wrap", fontSize: 12, opacity: 0.8 }}>{error.message}{"\n"}{error.stack?.split("\n").slice(0, 6).join("\n")}</pre>
        <button className="btn" onClick={() => { window.location.hash = ""; window.location.reload(); }}>Back to the start</button>
      </div>
    );
  }
}
