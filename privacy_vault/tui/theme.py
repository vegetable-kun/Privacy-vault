"""Inline Textual CSS (string constant so no package-data / MANIFEST issues)."""

TUI_CSS = """
Screen {
    background: $background;
}

/* Top summary & action bar */
#topbar {
    height: 1;
    width: 1fr;
    layout: horizontal;
    background: $panel;
    padding: 0 1;
    align: left middle;
}
#top-summary {
    width: 1fr;
    height: 1;
    content-align: left middle;
    text-overflow: ellipsis;
    color: $text;
}
#topbar Button {
    width: auto;
    min-width: 0;
    height: 1;
    border: none;
    margin-left: 1;
}
#btn-top-keymap {
    background: $primary-darken-2;
}

/* Three-column workbench */
#workbench {
    width: 1fr;
    height: 1fr;
    layout: horizontal;
}
#left-pane {
    width: 24;
    min-width: 18;
    max-width: 32;
    height: 1fr;
    border-right: solid $primary-darken-2;
    background: $surface;
}
.pane-title {
    height: 1;
    padding: 0 1;
    background: $primary-darken-3;
    color: $text;
    text-style: bold;
    text-overflow: ellipsis;
}
#platform-list {
    height: 1fr;
    background: $surface;
}
ListItem {
    height: 1;
    padding: 0 1;
}
ListItem.-highlighted {
    background: $primary-darken-1;
    color: $text;
}

#mid-pane {
    width: 3fr;
    height: 1fr;
    layout: vertical;
}
#search-bar {
    height: 3;
    width: 1fr;
    padding: 0 1;
    align: left middle;
}
#search-input {
    width: 1fr;
}
#btn-scope {
    width: auto;
    min-width: 0;
    margin-left: 1;
}
#entries-table {
    height: 1fr;
    width: 1fr;
}
#mid-status {
    height: 1;
    padding: 0 1;
    color: $text-muted;
    background: $surface;
    text-overflow: ellipsis;
}

#detail-pane {
    width: 2fr;
    height: 1fr;
    min-width: 28;
    border-left: solid $primary-darken-2;
    background: $surface;
}

/* Reusable DetailPanelView */
DetailPanelView {
    height: 1fr;
    width: 1fr;
    layout: vertical;
}
DetailPanelView .detail-header {
    height: 1;
    padding: 0 1;
    background: $primary-darken-3;
    color: $text;
    text-style: bold;
    text-overflow: ellipsis;
}
DetailPanelView .detail-list {
    height: 1fr;
    background: $surface;
}
DetailPanelView .detail-footer {
    height: 1;
    padding: 0 1;
    color: $text-muted;
    background: $surface;
    text-overflow: ellipsis;
}

/* Bottom status & hint bars */
#statusbar {
    height: 1;
    width: 1fr;
    padding: 0 1;
    background: $panel;
    text-overflow: ellipsis;
}
#statusbar.info {
    color: $text;
}
#statusbar.success {
    color: $success;
}
#statusbar.warn {
    color: $warning;
    text-style: bold;
}
#statusbar.error {
    color: $error;
    text-style: bold;
}
#hintbar {
    height: 1;
    width: 1fr;
    padding: 0 1;
    background: $primary-darken-3;
    color: $text-muted;
    text-overflow: ellipsis;
}

/* Responsive breakpoints */
#workbench.narrow #detail-pane {
    display: none;
}
#workbench.tiny #detail-pane {
    display: none;
}
#workbench.tiny #left-pane {
    display: none;
}
Screen.narrow #topbar .top-optional {
    display: none;
}
Screen.tiny #topbar Button {
    display: none;
}

/* Modal dialogs */
ModalScreen {
    align: center middle;
    background: $background 60%;
}
.modal-box {
    width: 64;
    max-width: 1fr;
    height: auto;
    max-height: 90%;
    background: $surface;
    border: round $primary;
    padding: 1 2;
    layout: vertical;
}
.modal-wide {
    width: 86;
}
.modal-title {
    height: auto;
    text-style: bold;
    color: $primary-lighten-1;
    margin-bottom: 1;
    text-overflow: ellipsis;
}
.modal-body {
    height: auto;
    margin-bottom: 1;
}
.modal-error {
    height: auto;
    min-height: 1;
    color: $error;
    text-style: bold;
    margin-top: 1;
}
.modal-warn {
    height: auto;
    color: $warning;
    margin-bottom: 1;
}
.button-row {
    height: 3;
    width: 1fr;
    align: right middle;
    margin-top: 1;
}
.button-row Button {
    margin-left: 2;
}
.form-row {
    height: auto;
    width: 1fr;
    margin-bottom: 1;
}
.form-label {
    width: 16;
    height: 3;
    content-align: left middle;
    padding-right: 1;
    text-overflow: ellipsis;
}
.form-input {
    width: 1fr;
}
.form-label-box {
    height: auto;
    width: 1fr;
    margin-bottom: 1;
}
.field-row {
    height: 3;
    width: 1fr;
    margin-bottom: 0;
}
.field-key {
    width: 28%;
}
.field-val {
    width: 1fr;
    margin-left: 1;
}
.field-del {
    width: auto;
    min-width: 0;
    margin-left: 1;
}
.form-scroll {
    height: auto;
    max-height: 28;
    width: 1fr;
    border: round $surface-lighten-2;
    padding: 0 1;
}
#palette-input {
    margin-bottom: 1;
}
#palette-list {
    height: 14;
    max-height: 50%;
    border: round $primary-darken-2;
}
#help-scroll {
    height: auto;
    max-height: 24;
    width: 1fr;
}
.help-line {
    height: 1;
}
.lock-box {
    width: 60;
    border: round $warning;
}
RadioSet {
    height: auto;
    margin-bottom: 1;
}
Checkbox {
    margin-bottom: 1;
}
#preview-table {
    height: 10;
    margin-bottom: 1;
}
.modal-detail-panel {
    height: 20;
    max-height: 45%;
    border: round $primary-darken-2;
}
#picker-list {
    height: 14;
    max-height: 50%;
    border: round $primary-darken-2;
}
#conflict-summary {
    margin-bottom: 1;
    text-style: bold;
}
"""
