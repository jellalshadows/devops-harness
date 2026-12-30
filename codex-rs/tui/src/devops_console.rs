//! Consola de operaciones DevOps: módulo aislado, datos puros, sin red.
//!
//! Muestra entorno, diff de render, semáforo de validación, árbol
//! umbrella/alias, memoria, aprobaciones y PRs con veredicto del revisor
//! a ciegas. Ratón (scroll por panel según puntero, clic en accionables)
//! y teclado siempre como alternativa (Tab/flechas/Enter).
//!
//! Enganche en la app: ver `devops-harness/docs-tui.md`. Este módulo no
//! conoce `App` ni `gh`; quien lo monte le pasa un [`OpsData`] ya cargado
//! y ejecuta las [`OpsAction`] que devuelve.

use crossterm::event::KeyCode;
use crossterm::event::KeyEvent;
use crossterm::event::KeyModifiers;
use crossterm::event::MouseButton;
use crossterm::event::MouseEvent;
use crossterm::event::MouseEventKind;
use ratatui::buffer::Buffer;
use ratatui::layout::Constraint;
use ratatui::layout::Layout;
use ratatui::layout::Position;
use ratatui::layout::Rect;
use ratatui::style::Color;
use ratatui::style::Modifier;
use ratatui::style::Style;
use ratatui::text::Line;
use ratatui::text::Span;
use ratatui::widgets::Block;
use ratatui::widgets::Borders;
use ratatui::widgets::Widget;

// ---------------------------------------------------------------- datos

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum EnvKind {
    Local,
    Staging,
    Production,
}

impl EnvKind {
    fn label(self) -> &'static str {
        match self {
            Self::Local => "LOCAL",
            Self::Staging => "STAGING",
            Self::Production => "PRO",
        }
    }

    /// Local neutro, staging ámbar, pro rojo. Imposible confundirlos.
    fn color(self) -> Color {
        match self {
            Self::Local => Color::Gray,
            Self::Staging => Color::Yellow,
            Self::Production => Color::Red,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Status {
    Ok,
    Warn,
    Fail,
    Pending,
}

impl Status {
    fn color(self) -> Color {
        match self {
            Self::Ok => Color::Green,
            Self::Warn => Color::Yellow,
            Self::Fail => Color::Red,
            Self::Pending => Color::Gray,
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Ok => "OK",
            Self::Warn => "AVISO",
            Self::Fail => "FALLO",
            Self::Pending => "…",
        }
    }
}

/// Veredicto del revisor a ciegas de un PR. Muy visual: color + palabra.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Verdict {
    Green,
    Amber,
    Red,
    Pending,
}

impl Verdict {
    fn color(self) -> Color {
        match self {
            Self::Green => Color::Green,
            Self::Amber => Color::Yellow,
            Self::Red => Color::Red,
            Self::Pending => Color::Gray,
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Green => "VERDE",
            Self::Amber => "ÁMBAR",
            Self::Red => "ROJO",
            Self::Pending => "SIN REVISAR",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) enum DiffKind {
    Add,
    Remove,
    #[default]
    Context,
}

#[derive(Clone, Debug, Default)]
pub(crate) struct DiffLine {
    pub(crate) kind: DiffKind,
    pub(crate) text: String,
}

#[derive(Clone, Debug)]
pub(crate) struct ValidationCheck {
    /// lint / esquema / tests / seguridad / secretos…
    pub(crate) name: String,
    pub(crate) status: Status,
    pub(crate) detail: String,
}

/// Nodo del árbol umbrella/alias, ya aplanado con su profundidad.
#[derive(Clone, Debug)]
pub(crate) struct AliasNode {
    pub(crate) depth: u8,
    pub(crate) name: String,
    pub(crate) chart: String,
    pub(crate) version: String,
    pub(crate) status: Status,
}

#[derive(Clone, Debug)]
pub(crate) struct MemoryEntry {
    pub(crate) when: String,
    pub(crate) text: String,
}

#[derive(Clone, Debug)]
pub(crate) struct Approval {
    pub(crate) id: String,
    pub(crate) title: String,
    pub(crate) detail: String,
}

#[derive(Clone, Debug)]
pub(crate) struct PullRequest {
    pub(crate) number: u32,
    pub(crate) repo: String,
    pub(crate) title: String,
    pub(crate) task: String,
    pub(crate) project: String,
    pub(crate) session: String,
    pub(crate) verdict: Verdict,
    pub(crate) verdict_note: String,
}

/// Todo lo que la consola pinta. Structs puros: sin red, sin `gh`.
#[derive(Clone, Debug)]
pub(crate) struct OpsData {
    pub(crate) env: EnvKind,
    pub(crate) context: String,
    pub(crate) namespace: String,
    pub(crate) diff: Vec<DiffLine>,
    pub(crate) checks: Vec<ValidationCheck>,
    pub(crate) aliases: Vec<AliasNode>,
    pub(crate) memory: Vec<MemoryEntry>,
    pub(crate) approvals: Vec<Approval>,
    pub(crate) prs: Vec<PullRequest>,
}

impl OpsData {
    /// Datos de ejemplo locales para `/ops`: sin red, sin `gh`, sin
    /// clúster. Etiquetados como ejemplo en pantalla; la carga real
    /// (helm/diff, checks, Engram, PRs) es fase posterior acordada.
    pub(crate) fn sample_local() -> Self {
        Self {
            env: EnvKind::Local,
            context: "ejemplo local · sin datos reales".into(),
            namespace: "—".into(),
            diff: vec![
                DiffLine {
                    kind: DiffKind::Context,
                    text: "# ejemplo: aquí irá el diff de helm template".into(),
                },
                DiffLine {
                    kind: DiffKind::Add,
                    text: "replicas: 2".into(),
                },
                DiffLine {
                    kind: DiffKind::Remove,
                    text: "replicas: 1".into(),
                },
            ],
            checks: vec![
                ValidationCheck {
                    name: "lint".into(),
                    status: Status::Ok,
                    detail: "ejemplo".into(),
                },
                ValidationCheck {
                    name: "esquema".into(),
                    status: Status::Warn,
                    detail: "ejemplo: sin ejecutar".into(),
                },
            ],
            aliases: vec![
                AliasNode {
                    depth: 0,
                    name: "umbrella".into(),
                    chart: "base (ejemplo)".into(),
                    version: "0.0.0".into(),
                    status: Status::Ok,
                },
                AliasNode {
                    depth: 1,
                    name: "api".into(),
                    chart: "app (ejemplo)".into(),
                    version: "0.0.0".into(),
                    status: Status::Ok,
                },
            ],
            memory: vec![MemoryEntry {
                when: "—".into(),
                text: "ejemplo: memoria global Engram sin conectar".into(),
            }],
            approvals: vec![Approval {
                id: "ejemplo".into(),
                title: "sin aprobaciones reales".into(),
                detail: "las acciones aún no se ejecutan".into(),
            }],
            prs: vec![PullRequest {
                number: 0,
                repo: "ejemplo".into(),
                title: "PR de ejemplo, no real".into(),
                task: "—".into(),
                project: "—".into(),
                session: "—".into(),
                verdict: Verdict::Amber,
                verdict_note: "revisor a ciegas sin conectar".into(),
            }],
        }
    }
}

// ------------------------------------------------------------- interacción

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Panel {
    Diff,
    Checks,
    Aliases,
    Prs,
    Approvals,
    Memory,
}

impl Panel {
    const ALL: [Panel; 6] = [
        Panel::Diff,
        Panel::Checks,
        Panel::Aliases,
        Panel::Prs,
        Panel::Approvals,
        Panel::Memory,
    ];

    fn title(self) -> &'static str {
        match self {
            Self::Diff => "Diff render",
            Self::Checks => "Validación",
            Self::Aliases => "Umbrella / alias",
            Self::Prs => "PRs · revisor a ciegas",
            Self::Approvals => "Aprobaciones",
            Self::Memory => "Memoria",
        }
    }

    fn index(self) -> usize {
        Self::ALL.iter().position(|p| *p == self).unwrap_or(0)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Selection {
    Check(usize),
    Alias(usize),
    Approval(usize),
    Pr(usize),
}

impl Selection {
    fn panel(self) -> Panel {
        match self {
            Self::Check(_) => Panel::Checks,
            Self::Alias(_) => Panel::Aliases,
            Self::Approval(_) => Panel::Approvals,
            Self::Pr(_) => Panel::Prs,
        }
    }

    fn index(self) -> usize {
        match self {
            Self::Check(i) | Self::Alias(i) | Self::Approval(i) | Self::Pr(i) => i,
        }
    }
}

/// Lo que la consola pide a quien la monta. Ella no ejecuta nada.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum OpsAction {
    InspectCheck(String),
    InspectAlias(String),
    Approve(String),
    OpenPr(u32),
    Close,
}

pub(crate) struct OpsConsole {
    data: OpsData,
    focus: Panel,
    selected: Option<Selection>,
    scrolls: [u16; 6],
    max_scrolls: [u16; 6],
    /// Rects del último render: el ratón actúa sobre lo pintado.
    panel_areas: Vec<(Panel, Rect)>,
    hit_areas: Vec<(Selection, Rect)>,
}

impl OpsConsole {
    pub(crate) fn new(data: OpsData) -> Self {
        Self {
            data,
            focus: Panel::Diff,
            selected: None,
            scrolls: [0; 6],
            max_scrolls: [0; 6],
            panel_areas: Vec::new(),
            hit_areas: Vec::new(),
        }
    }

    pub(crate) fn set_data(&mut self, data: OpsData) {
        self.data = data;
        self.selected = None;
        self.scrolls = [0; 6];
    }

    fn line_count(&self, panel: Panel) -> usize {
        match panel {
            Panel::Diff => self.data.diff.len(),
            Panel::Checks => self.data.checks.len(),
            Panel::Aliases => self.data.aliases.len(),
            Panel::Prs => self.data.prs.len() * 2,
            Panel::Approvals => self.data.approvals.len(),
            Panel::Memory => self.data.memory.len(),
        }
    }

    fn item_count(&self, panel: Panel) -> usize {
        match panel {
            Panel::Checks => self.data.checks.len(),
            Panel::Aliases => self.data.aliases.len(),
            Panel::Approvals => self.data.approvals.len(),
            Panel::Prs => self.data.prs.len(),
            Panel::Diff | Panel::Memory => 0,
        }
    }

    fn selection_for(&self, panel: Panel, index: usize) -> Option<Selection> {
        if index >= self.item_count(panel) {
            return None;
        }
        Some(match panel {
            Panel::Checks => Selection::Check(index),
            Panel::Aliases => Selection::Alias(index),
            Panel::Approvals => Selection::Approval(index),
            Panel::Prs => Selection::Pr(index),
            Panel::Diff | Panel::Memory => return None,
        })
    }

    fn activate(&self, selection: Selection) -> Option<OpsAction> {
        Some(match selection {
            Selection::Check(i) => OpsAction::InspectCheck(self.data.checks.get(i)?.name.clone()),
            Selection::Alias(i) => OpsAction::InspectAlias(self.data.aliases.get(i)?.name.clone()),
            Selection::Approval(i) => OpsAction::Approve(self.data.approvals.get(i)?.id.clone()),
            Selection::Pr(i) => OpsAction::OpenPr(self.data.prs.get(i)?.number),
        })
    }

    fn scroll_panel(&mut self, panel: Panel, delta: i32) {
        let idx = panel.index();
        let max = self.max_scrolls[idx].max((self.line_count(panel) as u16).saturating_sub(1));
        let next = (self.scrolls[idx] as i32 + delta).clamp(0, max as i32);
        self.scrolls[idx] = next as u16;
    }

    /// Mueve la selección dentro del panel enfocado; en paneles sin
    /// accionables (diff, memoria) las flechas hacen scroll.
    fn move_selection(&mut self, delta: i32) {
        let panel = self.focus;
        let count = self.item_count(panel);
        if count == 0 {
            self.scroll_panel(panel, delta);
            return;
        }
        let current = match self.selected {
            Some(sel) if sel.panel() == panel => sel.index() as i32,
            _ if delta > 0 => -1,
            _ => count as i32,
        };
        let next = (current + delta).clamp(0, count as i32 - 1) as usize;
        self.selected = self.selection_for(panel, next);
        self.ensure_visible(panel, next);
    }

    fn ensure_visible(&mut self, panel: Panel, item: usize) {
        // Fila del ítem dentro del panel (los PR ocupan 2 filas).
        let row = if panel == Panel::Prs { item * 2 } else { item } as u16;
        let idx = panel.index();
        let height = self
            .panel_areas
            .iter()
            .find(|(p, _)| *p == panel)
            .map(|(_, area)| area.height.saturating_sub(2))
            .unwrap_or(0);
        if height == 0 {
            return;
        }
        if row < self.scrolls[idx] {
            self.scrolls[idx] = row;
        } else if row >= self.scrolls[idx] + height {
            self.scrolls[idx] = row + 1 - height;
        }
    }

    pub(crate) fn handle_key(&mut self, key: KeyEvent) -> Option<OpsAction> {
        match key.code {
            KeyCode::Esc | KeyCode::Char('q') => Some(OpsAction::Close),
            KeyCode::Tab => {
                let next = (self.focus.index() + 1) % Panel::ALL.len();
                self.focus = Panel::ALL[next];
                self.selected = self.selection_for(self.focus, 0);
                None
            }
            KeyCode::BackTab => {
                let next = (self.focus.index() + Panel::ALL.len() - 1) % Panel::ALL.len();
                self.focus = Panel::ALL[next];
                self.selected = self.selection_for(self.focus, 0);
                None
            }
            KeyCode::Down | KeyCode::Char('j') => {
                self.move_selection(1);
                None
            }
            KeyCode::Up | KeyCode::Char('k') => {
                self.move_selection(-1);
                None
            }
            KeyCode::PageDown => {
                self.scroll_panel(self.focus, 5);
                None
            }
            KeyCode::PageUp => {
                self.scroll_panel(self.focus, -5);
                None
            }
            KeyCode::Enter => self.selected.and_then(|sel| self.activate(sel)),
            KeyCode::Char('c') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                Some(OpsAction::Close)
            }
            _ => None,
        }
    }

    pub(crate) fn handle_mouse(&mut self, event: MouseEvent) -> Option<OpsAction> {
        let point = Position::new(event.column, event.row);
        match event.kind {
            MouseEventKind::ScrollDown | MouseEventKind::ScrollUp => {
                let panel = self
                    .panel_areas
                    .iter()
                    .find(|(_, area)| area.contains(point))
                    .map(|(panel, _)| *panel)?;
                self.focus = panel;
                let delta = if event.kind == MouseEventKind::ScrollDown {
                    3
                } else {
                    -3
                };
                self.scroll_panel(panel, delta);
                None
            }
            MouseEventKind::Down(MouseButton::Left) => {
                if let Some((selection, _)) = self
                    .hit_areas
                    .iter()
                    .find(|(_, area)| area.contains(point))
                    .copied()
                {
                    self.focus = selection.panel();
                    if self.selected == Some(selection) {
                        // Segundo clic sobre lo ya seleccionado: actúa,
                        // igual que Enter con teclado.
                        return self.activate(selection);
                    }
                    self.selected = Some(selection);
                    return None;
                }
                if let Some((panel, _)) = self
                    .panel_areas
                    .iter()
                    .find(|(_, area)| area.contains(point))
                    .copied()
                {
                    self.focus = panel;
                }
                None
            }
            _ => None,
        }
    }

    // ------------------------------------------------------------ render

    pub(crate) fn render(&mut self, area: Rect, buf: &mut Buffer) {
        self.panel_areas.clear();
        self.hit_areas.clear();
        if area.height < 4 || area.width < 20 {
            buf.set_string(
                area.x,
                area.y,
                "consola: terminal pequeña",
                Style::default(),
            );
            return;
        }
        let rows = Layout::vertical([
            Constraint::Length(1),
            Constraint::Min(0),
            Constraint::Length(1),
        ])
        .split(area);
        self.render_header(rows[0], buf);
        let cols = Layout::horizontal([Constraint::Percentage(52), Constraint::Percentage(48)])
            .split(rows[1]);
        let left = Layout::vertical([Constraint::Percentage(62), Constraint::Percentage(38)])
            .split(cols[0]);
        let right = Layout::vertical([
            Constraint::Percentage(28),
            Constraint::Percentage(34),
            Constraint::Percentage(18),
            Constraint::Percentage(20),
        ])
        .split(cols[1]);
        self.render_panel(Panel::Diff, left[0], buf);
        self.render_panel(Panel::Checks, left[1], buf);
        self.render_panel(Panel::Aliases, right[0], buf);
        self.render_panel(Panel::Prs, right[1], buf);
        self.render_panel(Panel::Approvals, right[2], buf);
        self.render_panel(Panel::Memory, right[3], buf);
        buf.set_string(
            rows[2].x,
            rows[2].y,
            " Tab panel · ↑↓ elegir · Enter actuar · clic selecciona, otro clic actúa · rueda scroll · q salir",
            Style::default().fg(Color::DarkGray),
        );
    }

    fn render_header(&self, area: Rect, buf: &mut Buffer) {
        let env = self.data.env;
        let style = Style::default()
            .bg(env.color())
            .fg(Color::Black)
            .add_modifier(Modifier::BOLD);
        buf.set_style(area, Style::default().bg(env.color()));
        let text = format!(
            " ● {}   ctx: {}   ns: {} ",
            env.label(),
            self.data.context,
            self.data.namespace
        );
        buf.set_string(area.x, area.y, text, style);
    }

    fn render_panel(&mut self, panel: Panel, area: Rect, buf: &mut Buffer) {
        self.panel_areas.push((panel, area));
        let focused = self.focus == panel;
        let border = if focused {
            Style::default()
                .fg(Color::Cyan)
                .add_modifier(Modifier::BOLD)
        } else {
            Style::default().fg(Color::DarkGray)
        };
        let title = format!(" {} ", panel.title());
        let block = Block::default()
            .borders(Borders::ALL)
            .title(title)
            .border_style(border);
        let inner = block.inner(area);
        block.render(area, buf);
        if inner.height == 0 || inner.width == 0 {
            return;
        }
        let lines = self.panel_lines(panel);
        let max_scroll = (lines.len() as u16).saturating_sub(inner.height);
        self.max_scrolls[panel.index()] = max_scroll;
        let scroll = self.scrolls[panel.index()].min(max_scroll);
        self.scrolls[panel.index()] = scroll;
        for (row, (line, selection)) in lines
            .into_iter()
            .skip(scroll as usize)
            .take(inner.height as usize)
            .enumerate()
        {
            let y = inner.y + row as u16;
            if let Some(selection) = selection {
                let hit = Rect::new(inner.x, y, inner.width, 1);
                self.hit_areas.push((selection, hit));
                if self.selected == Some(selection) {
                    buf.set_style(hit, Style::default().bg(Color::DarkGray));
                }
            }
            buf.set_line(inner.x, y, &line, inner.width);
        }
        if max_scroll > 0 {
            let hint = format!(" {}/{} ", scroll + 1, max_scroll + 1);
            let x = area.x + area.width.saturating_sub(hint.len() as u16 + 1);
            buf.set_string(x, area.y + area.height - 1, hint, border);
        }
    }

    fn panel_lines(&self, panel: Panel) -> Vec<(Line<'static>, Option<Selection>)> {
        match panel {
            Panel::Diff => self
                .data
                .diff
                .iter()
                .map(|line| {
                    let (sign, color) = match line.kind {
                        DiffKind::Add => ("+", Color::Green),
                        DiffKind::Remove => ("-", Color::Red),
                        DiffKind::Context => (" ", Color::Gray),
                    };
                    (
                        Line::from(vec![
                            Span::styled(sign, Style::default().fg(color)),
                            Span::styled(format!(" {}", line.text), Style::default().fg(color)),
                        ]),
                        None,
                    )
                })
                .collect(),
            Panel::Checks => self
                .data
                .checks
                .iter()
                .enumerate()
                .map(|(i, check)| {
                    (
                        Line::from(vec![
                            Span::styled(
                                "● ",
                                Style::default()
                                    .fg(check.status.color())
                                    .add_modifier(Modifier::BOLD),
                            ),
                            Span::raw(format!("{:<10}", check.name)),
                            Span::styled(
                                format!("{:<6}", check.status.label()),
                                Style::default().fg(check.status.color()),
                            ),
                            Span::styled(
                                check.detail.clone(),
                                Style::default().fg(Color::DarkGray),
                            ),
                        ]),
                        Some(Selection::Check(i)),
                    )
                })
                .collect(),
            Panel::Aliases => self
                .data
                .aliases
                .iter()
                .enumerate()
                .map(|(i, node)| {
                    let indent = "  ".repeat(node.depth as usize);
                    let branch = if node.depth == 0 { "" } else { "├─ " };
                    (
                        Line::from(vec![
                            Span::raw(format!("{indent}{branch}{} ", node.name)),
                            Span::styled(
                                format!("{}@{} ", node.chart, node.version),
                                Style::default().fg(Color::DarkGray),
                            ),
                            Span::styled(
                                "●",
                                Style::default()
                                    .fg(node.status.color())
                                    .add_modifier(Modifier::BOLD),
                            ),
                        ]),
                        Some(Selection::Alias(i)),
                    )
                })
                .collect(),
            Panel::Prs => self
                .data
                .prs
                .iter()
                .enumerate()
                .flat_map(|(i, pr)| {
                    let verdict_style = Style::default()
                        .fg(pr.verdict.color())
                        .add_modifier(Modifier::BOLD);
                    [
                        (
                            Line::from(vec![
                                Span::styled("● ", verdict_style),
                                Span::styled(format!("{:<12}", pr.verdict.label()), verdict_style),
                                Span::raw(format!("#{} {}", pr.number, pr.title)),
                            ]),
                            Some(Selection::Pr(i)),
                        ),
                        (
                            Line::from(Span::styled(
                                format!(
                                    "   {} · {} · {} · {} · {}",
                                    pr.repo, pr.task, pr.project, pr.session, pr.verdict_note
                                ),
                                Style::default().fg(Color::DarkGray),
                            )),
                            Some(Selection::Pr(i)),
                        ),
                    ]
                })
                .collect(),
            Panel::Approvals => self
                .data
                .approvals
                .iter()
                .enumerate()
                .map(|(i, approval)| {
                    (
                        Line::from(vec![
                            Span::styled(
                                "● ",
                                Style::default()
                                    .fg(Color::Yellow)
                                    .add_modifier(Modifier::BOLD),
                            ),
                            Span::raw(format!("{} {} ", approval.id, approval.title)),
                            Span::styled(
                                approval.detail.clone(),
                                Style::default().fg(Color::DarkGray),
                            ),
                        ]),
                        Some(Selection::Approval(i)),
                    )
                })
                .collect(),
            Panel::Memory => self
                .data
                .memory
                .iter()
                .map(|entry| {
                    (
                        Line::from(vec![
                            Span::styled(
                                format!("{} ", entry.when),
                                Style::default().fg(Color::DarkGray),
                            ),
                            Span::raw(entry.text.clone()),
                        ]),
                        None,
                    )
                })
                .collect(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ratatui::Terminal;
    use ratatui::backend::TestBackend;

    fn fixture() -> OpsData {
        OpsData {
            env: EnvKind::Production,
            context: "eks-pro".into(),
            namespace: "padel".into(),
            diff: (0..30)
                .map(|i| DiffLine {
                    kind: if i % 2 == 0 {
                        DiffKind::Add
                    } else {
                        DiffKind::Remove
                    },
                    text: format!("replicas: {i}"),
                })
                .collect(),
            checks: vec![
                ValidationCheck {
                    name: "lint".into(),
                    status: Status::Ok,
                    detail: "helm lint".into(),
                },
                ValidationCheck {
                    name: "esquema".into(),
                    status: Status::Ok,
                    detail: "kubeconform".into(),
                },
                ValidationCheck {
                    name: "tests".into(),
                    status: Status::Warn,
                    detail: "2 skipped".into(),
                },
                ValidationCheck {
                    name: "seguridad".into(),
                    status: Status::Fail,
                    detail: "trivy: 1 HIGH".into(),
                },
                ValidationCheck {
                    name: "secretos".into(),
                    status: Status::Ok,
                    detail: "gitleaks".into(),
                },
            ],
            aliases: vec![
                AliasNode {
                    depth: 0,
                    name: "umbrella".into(),
                    chart: "base".into(),
                    version: "1.2.0".into(),
                    status: Status::Ok,
                },
                AliasNode {
                    depth: 1,
                    name: "api".into(),
                    chart: "app".into(),
                    version: "0.9.1".into(),
                    status: Status::Ok,
                },
                AliasNode {
                    depth: 1,
                    name: "worker".into(),
                    chart: "app".into(),
                    version: "0.9.0".into(),
                    status: Status::Warn,
                },
            ],
            memory: vec![MemoryEntry {
                when: "hoy".into(),
                text: "alias por servicio, no por entorno".into(),
            }],
            approvals: vec![Approval {
                id: "A1".into(),
                title: "apply staging".into(),
                detail: "helm upgrade".into(),
            }],
            prs: vec![
                PullRequest {
                    number: 42,
                    repo: "infra".into(),
                    title: "chart base".into(),
                    task: "T-1".into(),
                    project: "umbrella".into(),
                    session: "s1".into(),
                    verdict: Verdict::Green,
                    verdict_note: "sin hallazgos".into(),
                },
                PullRequest {
                    number: 43,
                    repo: "infra".into(),
                    title: "subir réplicas".into(),
                    task: "T-2".into(),
                    project: "umbrella".into(),
                    session: "s2".into(),
                    verdict: Verdict::Red,
                    verdict_note: "sin límites de recursos".into(),
                },
            ],
        }
    }

    fn screen(console: &mut OpsConsole, width: u16, height: u16) -> String {
        let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
        terminal
            .draw(|frame| console.render(frame.area(), frame.buffer_mut()))
            .unwrap();
        terminal.backend().to_string()
    }

    fn key(code: KeyCode) -> KeyEvent {
        // `KeyEvent::new`, no literal: el crossterm del fork añade
        // campos (p. ej. `base_layout`) que el literal no conoce.
        KeyEvent::new(code, KeyModifiers::NONE)
    }

    fn mouse(kind: MouseEventKind, column: u16, row: u16) -> MouseEvent {
        MouseEvent {
            kind,
            column,
            row,
            modifiers: KeyModifiers::NONE,
        }
    }

    /// Centro del hit-area de una selección, según el último render.
    fn hit_center(console: &OpsConsole, selection: Selection) -> (u16, u16) {
        let (_, area) = console
            .hit_areas
            .iter()
            .find(|(sel, _)| *sel == selection)
            .unwrap();
        (area.x + 1, area.y)
    }

    #[test]
    fn render_snapshot_shows_all_panels_and_verdicts() {
        let mut console = OpsConsole::new(fixture());
        let text = screen(&mut console, 110, 34);
        for expected in [
            "● PRO",
            "ctx: eks-pro",
            "Diff render",
            "Validación",
            "lint",
            "seguridad",
            "FALLO",
            "Umbrella / alias",
            "├─ api",
            "PRs · revisor a ciegas",
            "VERDE",
            "ROJO",
            "#42 chart base",
            "infra · T-1 · umbrella · s1",
            "Aprobaciones",
            "apply staging",
            "Memoria",
            "alias por servicio",
            "Tab panel",
        ] {
            assert!(text.contains(expected), "falta {expected:?} en:\n{text}");
        }
    }

    #[test]
    fn env_header_color_matches_environment() {
        for (env, color) in [
            (EnvKind::Local, Color::Gray),
            (EnvKind::Staging, Color::Yellow),
            (EnvKind::Production, Color::Red),
        ] {
            let mut data = fixture();
            data.env = env;
            let mut console = OpsConsole::new(data);
            let mut terminal = Terminal::new(TestBackend::new(80, 24)).unwrap();
            terminal
                .draw(|frame| console.render(frame.area(), frame.buffer_mut()))
                .unwrap();
            assert_eq!(terminal.backend().buffer()[(0, 0)].bg, color);
        }
    }

    #[test]
    fn click_selects_pr_and_alias_second_click_acts() {
        let mut console = OpsConsole::new(fixture());
        screen(&mut console, 110, 34);

        let (x, y) = hit_center(&console, Selection::Pr(1));
        assert_eq!(
            console.handle_mouse(mouse(MouseEventKind::Down(MouseButton::Left), x, y)),
            None
        );
        assert_eq!(console.selected, Some(Selection::Pr(1)));
        assert_eq!(console.focus, Panel::Prs);
        assert_eq!(
            console.handle_mouse(mouse(MouseEventKind::Down(MouseButton::Left), x, y)),
            Some(OpsAction::OpenPr(43))
        );

        let (x, y) = hit_center(&console, Selection::Alias(2));
        console.handle_mouse(mouse(MouseEventKind::Down(MouseButton::Left), x, y));
        assert_eq!(console.selected, Some(Selection::Alias(2)));
        assert_eq!(
            console.handle_mouse(mouse(MouseEventKind::Down(MouseButton::Left), x, y)),
            Some(OpsAction::InspectAlias("worker".into()))
        );
    }

    #[test]
    fn wheel_scrolls_only_panel_under_pointer() {
        let mut console = OpsConsole::new(fixture());
        screen(&mut console, 110, 34);
        let diff_area = console
            .panel_areas
            .iter()
            .find(|(panel, _)| *panel == Panel::Diff)
            .unwrap()
            .1;
        console.handle_mouse(mouse(
            MouseEventKind::ScrollDown,
            diff_area.x + 2,
            diff_area.y + 2,
        ));
        assert_eq!(console.scrolls[Panel::Diff.index()], 3);
        assert_eq!(console.scrolls[Panel::Checks.index()], 0);
        assert_eq!(console.focus, Panel::Diff);

        console.handle_mouse(mouse(
            MouseEventKind::ScrollUp,
            diff_area.x + 2,
            diff_area.y + 2,
        ));
        assert_eq!(console.scrolls[Panel::Diff.index()], 0);
    }

    #[test]
    fn keyboard_equivalent_to_mouse() {
        let mut console = OpsConsole::new(fixture());
        screen(&mut console, 110, 34);
        // Tab: Diff -> Checks -> Aliases -> PRs, selección inicial = primero.
        for _ in 0..3 {
            console.handle_key(key(KeyCode::Tab));
        }
        assert_eq!(console.focus, Panel::Prs);
        assert_eq!(console.selected, Some(Selection::Pr(0)));
        console.handle_key(key(KeyCode::Down));
        assert_eq!(console.selected, Some(Selection::Pr(1)));
        assert_eq!(
            console.handle_key(key(KeyCode::Enter)),
            Some(OpsAction::OpenPr(43))
        );
        // Shift-Tab vuelve; flechas en diff hacen scroll.
        console.handle_key(key(KeyCode::BackTab));
        console.handle_key(key(KeyCode::BackTab));
        console.handle_key(key(KeyCode::BackTab));
        assert_eq!(console.focus, Panel::Diff);
        console.handle_key(key(KeyCode::Down));
        assert_eq!(console.scrolls[Panel::Diff.index()], 1);
        assert_eq!(
            console.handle_key(key(KeyCode::Char('q'))),
            Some(OpsAction::Close)
        );
    }
}
