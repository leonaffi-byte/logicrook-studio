// SPDX-License-Identifier: MPL-2.0
use crate::{
    graph::{Block, Graph, Link, PORTS},
    ip::CATALOG,
    theme::{self, pal},
    wizards::GeneratedFile,
};
use eframe::egui::{self, pos2, vec2, Align2, FontId, Rect, Sense, Stroke, Ui};
use std::{collections::BTreeMap, fs};

pub struct Editor {
    graph: Graph,
    selected: usize,
    catalog: usize,
    filter: String,
    message: Result<String, String>,
}
impl Default for Editor {
    fn default() -> Self {
        Self {
            graph: Graph::default(),
            selected: 1,
            catalog: 0,
            filter: String::new(),
            message: Ok(String::new()),
        }
    }
}

impl Editor {
    fn save(&mut self, verilog: bool) {
        let data = if verilog {
            self.graph.hdl()
        } else {
            self.graph.json()
        };
        let (name, extension) = if verilog {
            ("graph_top.v", "v")
        } else {
            ("diagram.json", "json")
        };
        if let Some(path) = rfd::FileDialog::new()
            .add_filter(extension, &[extension])
            .set_file_name(name)
            .save_file()
        {
            self.message = data
                .and_then(|s| fs::write(&path, s).map_err(|e| e.to_string()))
                .map(|_| format!("Saved {}", path.display()));
        }
    }

    fn diagram(&mut self, ui: &mut Ui) {
        let p = pal();
        let widest = self
            .graph
            .blocks
            .iter()
            .map(|b| {
                let d = &PORTS[&b.core];
                d.inputs.len().max(d.outputs.len())
            })
            .max()
            .unwrap_or(1);
        let h = 78. + widest as f32 * 22.;
        let w = 232.;
        let gap = 54.;
        let margin = 20.;
        egui::ScrollArea::both()
            .id_salt("network")
            .max_height(320.)
            .auto_shrink([false, true])
            .show(ui, |ui| {
                let size = vec2(
                    (w + gap) * self.graph.blocks.len() as f32 + 2. * margin - gap,
                    h + 2. * margin,
                );
                let (region, _) = ui.allocate_exact_size(size, Sense::hover());
                let origin = region.min + vec2(margin, margin);
                let mut pins = BTreeMap::new();
                let mut widths = BTreeMap::new();
                for (index, b) in self.graph.blocks.iter().enumerate() {
                    let def = &PORTS[&b.core];
                    let rect = Rect::from_min_size(
                        origin + vec2(index as f32 * (w + gap), 0.),
                        vec2(w, h),
                    );
                    let hit =
                        ui.interact(rect, ui.make_persistent_id(("block", b.id)), Sense::click());
                    if hit.clicked() {
                        self.selected = index;
                    }
                    let draw = ui.painter();
                    let focus = index == self.selected;
                    draw.rect_filled(rect, 8., if focus { p.accent_soft } else { p.surface });
                    draw.rect_stroke(
                        rect,
                        8.,
                        Stroke::new(
                            if focus { 2.0_f32 } else { 1.0_f32 },
                            if focus || hit.hovered() {
                                p.accent
                            } else {
                                p.border_strong
                            },
                        ),
                    );
                    draw.text(
                        rect.min + vec2(12., 12.),
                        Align2::LEFT_TOP,
                        format!("b{}  {}", b.id, b.core),
                        FontId::monospace(13.),
                        p.text,
                    );
                    let detail = match (b.divide, def.clock.is_some(), def.reset.as_deref()) {
                        (Some(n), _, _) => format!("clk / {n}"),
                        (_, true, Some("sync_high")) => "clk   ·   sync reset".into(),
                        (_, true, Some(_)) => "clk   ·   async reset".into(),
                        (_, true, None) => "clk".into(),
                        _ => "Combinational".into(),
                    };
                    draw.text(
                        rect.min + vec2(12., 34.),
                        Align2::LEFT_TOP,
                        detail,
                        FontId::proportional(12.),
                        p.text_muted,
                    );
                    draw.line_segment(
                        [rect.min + vec2(0., 55.), rect.min + vec2(w, 55.)],
                        Stroke::new(1.0_f32, p.border),
                    );
                    for (out, list) in [(false, &def.inputs), (true, &def.outputs)] {
                        for (row, port) in list.iter().enumerate() {
                            let at = pos2(
                                if out { rect.right() } else { rect.left() },
                                rect.top() + 73. + row as f32 * 22.,
                            );
                            let key = b.pin(&port.name);
                            let label = format!("{} {}", port.name, port.kind());
                            draw.text(
                                at + vec2(if out { -10. } else { 10. }, 0.),
                                if out {
                                    Align2::RIGHT_CENTER
                                } else {
                                    Align2::LEFT_CENTER
                                },
                                label,
                                FontId::monospace(11.),
                                p.text,
                            );
                            draw.circle_filled(at, 4., if out { p.success } else { p.accent });
                            widths.insert(key.clone(), port.width);
                            pins.insert(key, at);
                        }
                    }
                }
                for (i, edge) in self.graph.links.iter().enumerate() {
                    let end = pins[&edge.to];
                    let Some(start) = pins.get(&edge.from).copied() else {
                        ui.painter().text(
                            end - vec2(9., 0.),
                            Align2::RIGHT_CENTER,
                            &edge.from,
                            FontId::monospace(12.),
                            p.accent,
                        );
                        continue;
                    };
                    let path = if end.x > start.x && end.x - start.x < gap * 1.5 {
                        let x = (start.x + end.x) * 0.5;
                        vec![start, pos2(x, start.y), pos2(x, end.y), end]
                    } else {
                        let y = origin.y + h + 6. + (i % 4) as f32 * 3.;
                        vec![
                            start,
                            start + vec2(15., 0.),
                            pos2(start.x + 15., y),
                            pos2(end.x - 15., y),
                            end - vec2(15., 0.),
                            end,
                        ]
                    };
                    ui.painter()
                        .add(egui::Shape::line(path, Stroke::new(1.6_f32, p.accent)));
                    if let Some(lo) = edge.lsb {
                        ui.painter().text(
                            end - vec2(6., 5.),
                            Align2::RIGHT_BOTTOM,
                            format!("[{}:{lo}]", lo + widths[&edge.to] - 1),
                            FontId::monospace(11.),
                            p.text_muted,
                        );
                    }
                }
            });
    }

    fn inspect(&mut self, ui: &mut Ui) {
        let b = self.graph.blocks[self.selected].clone();
        let def = &PORTS[&b.core];
        let mut remove = false;
        ui.horizontal_wrapped(|ui| {
            ui.label(theme::strong(format!("b{}   {}", b.id, b.core)));
            if let Some(divide) = self.graph.blocks[self.selected].divide.as_mut() {
                ui.label("Divide by");
                ui.add(egui::DragValue::new(divide).range(1..=1_000_000_000));
            }
            if ui
                .add_enabled(
                    self.graph.blocks.len() > 1,
                    egui::Button::new("Remove block"),
                )
                .clicked()
            {
                remove = true;
            }
        });
        if let Some(entry) = CATALOG.iter().find(|e| e.id == b.core) {
            ui.label(theme::muted(entry.description));
        }
        for port in &def.inputs {
            let to = b.pin(&port.name);
            let original = self.graph.links.iter().find(|e| e.to == to).cloned();
            let mut value = original.clone();
            let label = |link: &Link| match link.lsb {
                Some(lo) => format!("{} [{}:{}]", link.from, lo + port.width - 1, lo),
                None => link.from.clone(),
            };
            let external = format!("External   b{}_{}", b.id, port.name);
            ui.horizontal_wrapped(|ui| {
                ui.monospace(format!("{:<16} {:<4}", port.name, port.kind()));
                egui::ComboBox::from_id_salt(("driver", &to))
                    .width(220.)
                    .selected_text(
                        value
                            .as_ref()
                            .map(&label)
                            .unwrap_or_else(|| external.clone()),
                    )
                    .show_ui(ui, |ui| {
                        ui.selectable_value(&mut value, None, external);
                        if port.name == "arst_in" {
                            return;
                        }
                        if port.width == 1 && !port.signed {
                            for bit in ["0", "1"] {
                                ui.selectable_value(
                                    &mut value,
                                    Some(Link {
                                        from: bit.into(),
                                        to: to.clone(),
                                        lsb: None,
                                    }),
                                    format!("Constant {bit}"),
                                );
                            }
                        }
                        for other in &self.graph.blocks {
                            if b.id == other.id {
                                continue;
                            }
                            for src in &PORTS[&other.core].outputs {
                                if src.signed != port.signed
                                    || src.width < port.width
                                    || (src.width > port.width && src.signed)
                                {
                                    continue;
                                }
                                let wire = Link {
                                    from: other.pin(&src.name),
                                    to: to.clone(),
                                    lsb: (src.width > port.width).then_some(0),
                                };
                                ui.selectable_value(&mut value, Some(wire.clone()), label(&wire));
                            }
                        }
                    });
                if let Some(link) = &mut value {
                    if let Some(at) = &mut link.lsb {
                        let width = self
                            .graph
                            .blocks
                            .iter()
                            .find_map(|node| {
                                PORTS[&node.core]
                                    .outputs
                                    .iter()
                                    .find(|p| node.pin(&p.name) == link.from)
                                    .map(|p| p.width)
                            })
                            .unwrap();
                        ui.label("First bit");
                        ui.add(egui::DragValue::new(at).range(0..=width - port.width));
                    }
                }
            });
            if original != value {
                let mut edited = self.graph.clone();
                edited.links.retain(|e| e.to != to);
                edited.links.extend(value);
                match edited.validate() {
                    Ok(()) => {
                        self.graph = edited;
                        self.message = Ok(String::new());
                    }
                    Err(e) => self.message = Err(e),
                }
            }
        }
        if remove {
            let prefix = format!("b{}.", b.id);
            self.graph
                .links
                .retain(|e| !e.to.starts_with(&prefix) && !e.from.starts_with(&prefix));
            self.graph.blocks.remove(self.selected);
            self.selected = self.selected.min(self.graph.blocks.len() - 1);
            self.message = Ok("Removed block. Disconnected inputs are now external.".into());
        }
    }

    pub fn ui(&mut self, ui: &mut Ui, project: bool, out: &mut Vec<GeneratedFile>) {
        egui::ScrollArea::vertical().id_salt("graph_body").show(ui,|ui|{
            ui.horizontal_wrapped(|ui|{
                ui.label(theme::strong("Block diagram"));
                if ui.button("Open").clicked(){
                    if let Some(path)=rfd::FileDialog::new().add_filter("Diagram",&["json"]).pick_file(){
                        match fs::read_to_string(&path).map_err(|e|e.to_string()).and_then(|s|Graph::parse(&s)){
                            Ok(g)=>{self.graph=g;self.selected=0;self.message=Ok(format!("Opened {}",path.display()));}
                            Err(e)=>self.message=Err(e),
                        }
                    }
                }
                if ui.button("Save diagram").clicked(){self.save(false);}
                if ui.button("Export Verilog").clicked(){self.save(true);}
                if ui.add_enabled(project,egui::Button::new("Add to project")).on_hover_text("Adds graph_top.v with all referenced module definitions. Avoid duplicate modules.").clicked(){
                    match self.graph.hdl(){
                        Ok(content)=>out.push(GeneratedFile{name:"graph_top.v".into(),content,append:false}),
                        Err(e)=>self.message=Err(e)
                    }
                }
            });
            ui.label(theme::muted("Select a block and choose its inputs below. Outputs and unconnected inputs become graph_top ports."));
            ui.add_space(4.);
            ui.horizontal_wrapped(|ui|{
                ui.add(egui::TextEdit::singleline(&mut self.filter).hint_text("Filter catalog").desired_width(128.));
                egui::ComboBox::from_id_salt("add_core").width(196.).selected_text(CATALOG[self.catalog].title).show_ui(ui,|ui|{
                    for (i,entry) in CATALOG.iter().enumerate().filter(|(_,e)|e.matches(&self.filter)){
                        ui.selectable_value(&mut self.catalog,i,entry.title);
                    }
                });
                if ui.add_enabled(self.graph.blocks.len()<128,egui::Button::new("+ Add block")).clicked(){
                    let id=(1..=129).find(|v|self.graph.blocks.iter().all(|b|b.id!=*v)).unwrap();
                    self.graph.blocks.push(Block::new(id,CATALOG[self.catalog].id));
                    self.selected=self.graph.blocks.len()-1;
                    self.message=Ok(String::new());
                }
            });
            self.diagram(ui);
            self.inspect(ui);
            if let Err(e)=&self.message{ui.colored_label(pal().danger,e);}
            else if let Ok(s)=&self.message{if !s.is_empty(){ui.label(theme::muted(s));}}
            ui.separator();
            egui::CollapsingHeader::new("Verilog preview").default_open(true).show(ui,|ui|{
                if let Ok(text)=self.graph.hdl(){egui::ScrollArea::both().max_height(310.).id_salt("graph_preview").show(ui,|ui|{ui.monospace(text);});}
            });
        });
    }
}
