from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static


class TokenMeter(Widget):
    """
    Token delegation meter: measured brain and Gemini usage.
    """

    DEFAULT_CSS = """
    TokenMeter {
        height: 8;
        border: round $primary;
        padding: 0 1;
    }
    TokenMeter #meter-title {
        color: $primary;
        text-style: bold;
        height: 1;
        margin-bottom: 1;
    }
    TokenMeter #brain-line {
        height: 1;
        color: $warning;
    }
    TokenMeter #gemini-line {
        height: 1;
        color: $accent;
    }
    TokenMeter #ratio-label {
        height: 1;
        color: $text-muted;
        margin-top: 1;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static("Token Meter — measured runs", id="meter-title")
        yield Static("Brain usage unavailable", id="brain-line")
        yield Static("Gemini:  0 tokens  (analysis + codegen)", id="gemini-line")
        yield Static("Delegation ratio unavailable", id="ratio-label")

    def refresh_data(
        self,
        brain: str,
        brain_used: int | None,
        gemini_tokens: int,
        ratio_pct: float | None,
    ) -> None:
        self.query_one("#brain-line", Static).update(
            f"{brain.title()} usage unavailable" if brain_used is None else f"{brain.title()}: {brain_used:,} tokens"
        )
        self.query_one("#gemini-line", Static).update(
            f"[cyan]Gemini:[/cyan]  {gemini_tokens:>10,} tokens  "
            "(analysis + codegen)"
        )
        self.query_one("#ratio-label", Static).update(
            "Delegation ratio unavailable" if ratio_pct is None
            else f"Delegation ratio: [bold]{ratio_pct:.1f}%[/bold] routed to Gemini"
        )
