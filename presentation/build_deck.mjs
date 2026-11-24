import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { Presentation, PresentationFile } from "@oai/artifact-tool";

const WORKSPACE = "/Users/zhangjintong/HKUST/nlp-final-project";
const SKILL_DIR =
  "/Users/zhangjintong/.codex/plugins/cache/openai-primary-runtime/presentations/26.1119.11507/skills/presentations";
const BUILD_DIR = path.join(WORKSPACE, "presentation", "build");
const PREVIEW_DIR = path.join(BUILD_DIR, "preview");
const OUTPUT_DIR = path.join(WORKSPACE, "presentation", "out");
const DRAFT = path.join(BUILD_DIR, "AgentEvo_NLP_5min_draft.pptx");
const FINAL = path.join(OUTPUT_DIR, "AgentEvo_NLP_5min_2026-11-25_EN_v2.pptx");

const FONT = "Hiragino Sans GB";
const INK = "#10283A";
const PAPER = "#FAFAF7";
const WHITE = "#FFFFFF";
const TEAL = "#17766F";
const TEAL_LIGHT = "#E6F2F0";
const BLUE_LIGHT = "#EAF0F5";
const AMBER = "#B98016";
const AMBER_LIGHT = "#FBF0D8";
const RED = "#A34343";
const RED_LIGHT = "#F8E9E7";
const MUTED = "#61707B";
const LINE = "#D9E0E4";

const { makeNativeBulletParagraphs, finalizePresentation } = await import(
  pathToFileURL(path.join(SKILL_DIR, "container_tools/artifact_tool_utils.mjs")).href
);

async function writeBlob(filePath, blob) {
  await fs.mkdir(path.dirname(filePath), { recursive: true });
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

function addText(
  slide,
  text,
  {
    left,
    top,
    width,
    height,
    size = "22pt",
    color = INK,
    bold = false,
    align = "left",
    valign = "top",
    name,
  },
) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    name,
    position: { left, top, width, height },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  shape.text = text;
  shape.text.style = {
    typeface: FONT,
    fontSize: size,
    bold,
    color,
    alignment: align,
    verticalAlignment: valign,
    autoFit: "none",
    wrap: "square",
  };
  return shape;
}

function addBullets(
  slide,
  items,
  { left, top, width, height, size = "19pt", color = INK, name, gap = 15 },
) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    name,
    position: { left, top, width, height },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
  });
  shape.text = makeNativeBulletParagraphs(items, {
    marginLeftPoints: 21,
    hangingPoints: 10,
    spaceAfterPoints: gap,
  });
  shape.text.style = {
    typeface: FONT,
    fontSize: size,
    color,
    autoFit: "none",
    wrap: "square",
  };
  return shape;
}

function addRule(slide, left, top, width, fill = LINE, height = 2) {
  return slide.shapes.add({
    geometry: "rect",
    position: { left, top, width, height },
    fill,
    line: { style: "solid", fill, width: 0 },
  });
}

function addNode(
  slide,
  text,
  left,
  top,
  width,
  height,
  { fill = WHITE, color = INK, size = "18pt", line = LINE } = {},
) {
  const shape = slide.shapes.add({
    geometry: "roundRect",
    position: { left, top, width, height },
    fill,
    line: { style: "solid", fill: line, width: 1 },
    borderRadius: "rounded-xl",
  });
  shape.text = text;
  shape.text.style = {
    typeface: FONT,
    fontSize: size,
    bold: true,
    color,
    alignment: "center",
    verticalAlignment: "middle",
    autoFit: "none",
    insets: { top: 8, right: 10, bottom: 8, left: 10 },
  };
  return shape;
}

function addArrow(slide, left, top, width, color = TEAL) {
  return slide.shapes.add({
    geometry: "rightArrow",
    position: { left, top, width, height: 18 },
    fill: color,
    line: { style: "solid", fill: color, width: 0 },
  });
}

function addHeader(presentation, title, section, notes) {
  const slide = presentation.slides.add();
  slide.background.fill = PAPER;
  addText(slide, section, {
    left: 72,
    top: 38,
    width: 700,
    height: 24,
    size: "11pt",
    color: TEAL,
    bold: true,
    name: "section-label",
  });
  addText(slide, title, {
    left: 72,
    top: 72,
    width: 1136,
    height: 70,
    size: "32pt",
    bold: true,
    name: "slide-title",
  });
  addRule(slide, 72, 148, 1136, LINE, 2);
  slide.speakerNotes.text = notes;
  return slide;
}

function addPageNumber(slide, page) {
  addText(slide, String(page).padStart(2, "0"), {
    left: 1166,
    top: 674,
    width: 42,
    height: 20,
    size: "10pt",
    color: MUTED,
    align: "right",
    name: "page-number",
  });
}

function styleTable(table) {
  table.borders.assign({ style: "solid", fill: LINE, width: 1 });
  table.styleOptions = { headerRow: true, bandedRows: true };
  for (let row = 0; row < table.rows.length; row += 1) {
    for (let column = 0; column < table.columns.length; column += 1) {
      const cell = table.getCell(row, column);
      cell.fill = row === 0 ? INK : row % 2 === 0 ? BLUE_LIGHT : WHITE;
      cell.text.style = {
        typeface: FONT,
        fontSize: row === 0 ? "16pt" : "18pt",
        bold: row === 0,
        color: row === 0 ? WHITE : INK,
        verticalAlignment: "middle",
      };
      cell.margins = { top: 10, right: 12, bottom: 10, left: 12 };
    }
  }
}

async function main() {
  await fs.mkdir(PREVIEW_DIR, { recursive: true });
  await fs.mkdir(OUTPUT_DIR, { recursive: true });
  const presentation = Presentation.create({
    slideSize: { width: 1280, height: 720 },
  });

  // 1. Cover
  {
    const slide = presentation.slides.add();
    slide.background.fill = INK;
    addText(slide, "MAIE5221 / ARIN5202 · FINAL PROJECT", {
      left: 80,
      top: 76,
      width: 620,
      height: 28,
      size: "12pt",
      bold: true,
      color: "#86CEC6",
      name: "course-label",
    });
    addText(slide, "AgentEvo", {
      left: 78,
      top: 152,
      width: 760,
      height: 112,
      size: "58pt",
      bold: true,
      color: WHITE,
      name: "deck-title",
    });
    addText(slide, "Multi-agent collaboration with verifiable delivery", {
      left: 82,
      top: 272,
      width: 820,
      height: 56,
      size: "27pt",
      color: "#DCE7EA",
      name: "deck-subtitle",
    });
    addRule(slide, 82, 360, 174, "#86CEC6", 5);
    addText(slide, "Team 27  ·  ZHANG Jintong  |  ZHOU Ran  |  HUANG Yiming", {
      left: 82,
      top: 422,
      width: 900,
      height: 36,
      size: "16pt",
      color: "#C5D4D9",
      name: "team",
    });
    addText(slide, "25 November 2026  ·  5 minutes", {
      left: 82,
      top: 598,
      width: 620,
      height: 32,
      size: "15pt",
      color: "#9FB4BC",
      name: "date",
    });
    slide.speakerNotes.text =
      "0:00–0:10. I will cover four things: our method, the mid-test results, how to read the in-class run, and what we learned.";
    addPageNumber(slide, 1);
  }

  // 2. Architecture
  {
    const slide = addHeader(
      presentation,
      "How a goal becomes a runnable delivery",
      "METHOD · SYSTEM DESIGN  ·  1 / 2",
      "0:10–1:05. The point is not that we have many agents. The point is that every handoff has an interface. A user creates a group and sends a goal in the workbench. The Lead proposes a task graph. The scheduler owns dependencies and concurrency. Workers use tools in private workspaces. The host records artifacts and execution evidence. Only after review does the project get assembled and delivered.",
    );

    const y = 218;
    const nodes = [
      ["Web / Group", "Goal, chat, files", 72],
      ["Lead plan", "Tasks, dependencies, acceptance", 294],
      ["DAG scheduler", "Concurrency and replans", 516],
      ["Worker loop", "Tools and workspace", 738],
      ["Review / deliver", "Snapshots, integration, release", 960],
    ];
    for (let i = 0; i < nodes.length; i += 1) {
      const [title, detail, left] = nodes[i];
      addNode(slide, title, left, y, 192, 82, {
        fill: i === 1 || i === 4 ? TEAL_LIGHT : WHITE,
        color: i === 1 || i === 4 ? TEAL : INK,
      });
      addText(slide, detail, {
        left,
        top: y + 94,
        width: 192,
        height: 42,
        size: "14pt",
        color: MUTED,
        align: "center",
      });
      if (i < nodes.length - 1) addArrow(slide, left + 198, y + 32, 18);
    }

    addRule(slide, 72, 392, 1136, LINE, 1);
    addText(slide, "Host owns the contract", {
      left: 72,
      top: 420,
      width: 650,
      height: 42,
      size: "24pt",
      bold: true,
      color: INK,
    });
    addBullets(
      slide,
      [
        "The model proposes tasks, actions and completion claims.",
        "The host validates schemas, persists DAG state and copies accepted artifacts.",
        "Execution evidence and hashes outrank a worker's written claim of success.",
      ],
      {
        left: 72,
        top: 474,
        width: 1080,
        height: 150,
        size: "18pt",
        gap: 12,
        name: "architecture-points",
      },
    );
    addPageNumber(slide, 2);
  }

  // 3. Controls
  {
    const slide = addHeader(
      presentation,
      "Interfaces define reliability",
      "METHOD · CONTROL PLANE  ·  2 / 2",
      "1:05–2:00. Three interfaces matter most. Execution: each agent has an isolated workspace and context, with group chat, direct messages and a task board. Evidence: artifacts are formal objects with hashes, revisions and provenance, not filenames guessed from chat. Repair: reviews return stable acceptance IDs and structured findings. Failed checks create dependent repair tasks, and original acceptance criteria are never silently weakened.",
    );
    const columns = [
      {
        x: 76,
        title: "Execution",
        color: TEAL,
        fill: TEAL_LIGHT,
        points: ["Private workspace", "Docker command boundary", "Group, DM and board"],
      },
      {
        x: 430,
        title: "Evidence",
        color: AMBER,
        fill: AMBER_LIGHT,
        points: ["Immutable artifact snapshot", "SHA-256 and revision", "Stable task_XXX:AC-NN"],
      },
      {
        x: 784,
        title: "Repair",
        color: RED,
        fill: RED_LIGHT,
        points: ["Structured review findings", "Dependent repair tasks", "Re-register after edits"],
      },
    ];
    for (const column of columns) {
      addRule(slide, column.x, 190, 310, column.color, 5);
      addText(slide, column.title, {
        left: column.x,
        top: 214,
        width: 310,
        height: 42,
        size: "25pt",
        bold: true,
        color: column.color,
      });
      addBullets(slide, column.points, {
        left: column.x,
        top: 286,
        width: 310,
        height: 184,
        size: "18pt",
        gap: 14,
        name: `${column.title.toLowerCase()}-points`,
      });
    }
    slide.shapes.add({
      geometry: "rect",
      position: { left: 76, top: 512, width: 1128, height: 92 },
      fill: INK,
      line: { style: "solid", fill: INK, width: 0 },
    });
    addText(slide, "Model decides. Host records, validates and gates.", {
      left: 108,
      top: 536,
      width: 1060,
      height: 48,
      size: "27pt",
      bold: true,
      color: WHITE,
      align: "center",
      valign: "middle",
    });
    addPageNumber(slide, 3);
  }

  // 4. Mid-test
  {
    const slide = addHeader(
      presentation,
      "Mid-test: from search to task closure",
      "MID-TEST RESULTS",
      "2:00–3:00. I will not merge different conditions into one attractive success rate. The HKGAI structural run on 19 November passed all six Canvas tasks. With DeepSeek, the latest three-way first-goal run passed two of three: newsroom and securities passed, while software still failed on evidence integrity. The full repair path also exposed fact-check corrections that were never applied to the published copy. Search is no longer the main bottleneck. Task closure, citation consistency and budget are. These are small-sample runs, not a full benchmark.",
    );
    const rows = [
      ["Run", "Result", "Key observation"],
      ["HKGAI structural run · 19 Nov", "6 / 6", "First stable six-task run; 132–1309 s"],
      ["DeepSeek first-goal parallel · 25 Nov", "2 / 3", "Research access fixed; software evidence still failed"],
      ["DeepSeek full repair path · 25 Nov", "1 / 4", "Strict review caught stale claims and transcript misuse"],
    ];
    for (let index = 0; index < rows.length; index += 1) {
      const [run, result, observation] = rows[index];
      const top = 196 + index * 68;
      if (index === 0) {
        slide.shapes.add({
          geometry: "rect",
          position: { left: 76, top, width: 1128, height: 52 },
          fill: INK,
          line: { style: "solid", fill: INK, width: 0 },
        });
      } else {
        addRule(slide, 76, top + 64, 1128, LINE, 1);
      }
      const color = index === 0 ? WHITE : INK;
      const secondary = index === 0 ? WHITE : MUTED;
      addText(slide, run, {
        left: 92,
        top: top + 13,
        width: 390,
        height: 34,
        size: index === 0 ? "15pt" : "17pt",
        color,
        bold: index === 0,
      });
      addText(slide, result, {
        left: 500,
        top: top + 13,
        width: 200,
        height: 34,
        size: index === 0 ? "15pt" : "18pt",
        color,
        bold: index === 0 || index === 1,
      });
      addText(slide, observation, {
        left: 716,
        top: top + 13,
        width: 470,
        height: 34,
        size: index === 0 ? "15pt" : "17pt",
        color: secondary,
        bold: index === 0,
      });
    }
    addText(slide, "Diagnosis", {
      left: 76,
      top: 500,
      width: 300,
      height: 36,
      size: "19pt",
      bold: true,
      color: TEAL,
    });
    addText(
      slide,
      "Long tasks fail when research, drafting and verification share one budget.",
      {
        left: 76,
        top: 544,
        width: 1090,
        height: 54,
        size: "20pt",
        bold: true,
        color: INK,
      },
    );
    addText(slide, "Small-sample experiments; conditions are recorded in the repository.", {
      left: 76,
      top: 622,
      width: 920,
      height: 30,
      size: "13pt",
      color: MUTED,
    });
    addPageNumber(slide, 4);
  }

  // 5. In-class evidence
  {
    const slide = addHeader(
      presentation,
      "In-class test: four evidence gates",
      "IN-CLASS TEST RESULTS",
      "3:00–4:00. The in-class task link arrives three slots before our turn. When the run starts, I will show four pieces of evidence: the task graph and dependencies, the real command and tool results, the artifact hash and revision, and the acceptance review plus integration and final delivery. If any gate is missing, the result is failure or needs_attention. An agent saying it is done is not completion. If the link or API fails, I will switch to a saved run and explain the same four gates.",
    );
    const stages = [
      ["01", "Task graph", "Dependencies and owners", TEAL_LIGHT, TEAL],
      ["02", "Execution", "Commands and tool result", BLUE_LIGHT, INK],
      ["03", "Artifact", "Hash, revision, provenance", AMBER_LIGHT, AMBER],
      ["04", "Gate", "AC review + integration", RED_LIGHT, RED],
    ];
    for (let i = 0; i < stages.length; i += 1) {
      const [number, title, detail, fill, color] = stages[i];
      const left = 76 + i * 284;
      addNode(slide, number, left, 206, 64, 64, {
        fill,
        color,
        size: "18pt",
        line: color,
      });
      addText(slide, title, {
        left: left + 82,
        top: 207,
        width: 180,
        height: 34,
        size: "21pt",
        bold: true,
        color: INK,
      });
      addText(slide, detail, {
        left,
        top: 288,
        width: 250,
        height: 58,
        size: "16pt",
        color: MUTED,
      });
      if (i < stages.length - 1) addArrow(slide, left + 256, 228, 18, LINE);
    }
    addRule(slide, 76, 386, 1128, INK, 2);
    addText(slide, "Reference run", {
      left: 76,
      top: 416,
      width: 400,
      height: 36,
      size: "19pt",
      bold: true,
      color: TEAL,
    });
    addText(slide, "Securities · 229.48 s · project_verified · project_delivered", {
      left: 76,
      top: 466,
      width: 1050,
      height: 42,
      size: "23pt",
      bold: true,
      color: INK,
    });
    addText(
      slide,
      "Pass requires all four gates. A plausible final sentence is not enough.",
      {
        left: 76,
        top: 542,
        width: 1000,
        height: 40,
        size: "19pt",
        color: MUTED,
      },
    );
    addPageNumber(slide, 5);
  }

  // 6. Reflection
  {
    const slide = addHeader(
      presentation,
      "Reflection: interfaces matter",
      "REFLECTION",
      "4:00–5:00. We initially assumed that more agents would be better, but controlled experiments showed no stable gain. What changed outcomes was the interface: where results live, whether artifacts are structured, whether the scorer is consistent, and how long tasks are split. The system now records failures and repair paths, but its weaknesses remain task budgets, long model outputs and weak independence when every role uses the same base model. The next step is a finer acceptance matrix and deterministic repair checks, not more agents.",
    );
    const sections = [
      {
        title: "What worked",
        color: TEAL,
        body: [
          "Host-owned artifacts and dependency handoff",
          "Strict review with structured repair findings",
          "Provider fallback and no-progress guards",
        ],
      },
      {
        title: "What did not",
        color: RED,
        body: [
          "Broad tasks still exhaust step budgets",
          "Long tool calls can truncate or return invalid JSON",
          "Same base model weakens the independence claim",
        ],
      },
      {
        title: "What we learned",
        color: AMBER,
        body: [
          "More agents do not guarantee better outcomes",
          "The evaluation interface changes measured ability",
          "Failure evidence is useful only when the gate stays strict",
        ],
      },
    ];
    for (let i = 0; i < sections.length; i += 1) {
      const section = sections[i];
      const left = 76 + i * 378;
      addRule(slide, left, 190, 350, section.color, 5);
      addText(slide, section.title, {
        left,
        top: 212,
        width: 350,
        height: 42,
        size: "24pt",
        bold: true,
        color: section.color,
      });
      addBullets(slide, section.body, {
        left,
        top: 280,
        width: 350,
        height: 210,
        size: "15pt",
        gap: 12,
        name: `${section.title.toLowerCase().replaceAll(" ", "-")}-points`,
      });
    }
    slide.shapes.add({
      geometry: "rect",
      position: { left: 76, top: 528, width: 1128, height: 92 },
      fill: INK,
      line: { style: "solid", fill: INK, width: 0 },
    });
    addText(slide, "Interfaces, not agent count.", {
      left: 102,
      top: 550,
      width: 760,
      height: 52,
      size: "30pt",
      bold: true,
      color: WHITE,
      valign: "middle",
    });
    addText(slide, "github.com/Exile-Zhang-T/nlp-final-project", {
      left: 795,
      top: 562,
      width: 420,
      height: 24,
      size: "11pt",
      color: "#AFC4CC",
      align: "right",
    });
    addPageNumber(slide, 6);
  }

  for (let i = 0; i < presentation.slides.items.length; i += 1) {
    const slide = presentation.slides.items[i];
    await writeBlob(
      path.join(PREVIEW_DIR, `slide-${String(i + 1).padStart(2, "0")}.png`),
      await presentation.export({ slide, format: "png", scale: 1 }),
    );
  }
  await writeBlob(
    path.join(PREVIEW_DIR, "deck-montage.webp"),
    await presentation.export({ format: "webp", montage: true }),
  );

  await (await PresentationFile.exportPptx(presentation)).save(DRAFT);

  const stagingDir = path.join(WORKSPACE, ".codex-finalizer");
  await fs.mkdir(stagingDir, { recursive: true });
  const result = await finalizePresentation({
    explicitTotalSlideCount: 6,
    requiredNativeTableOwnerSlides: [],
    workspaceDir: WORKSPACE,
    candidatePath: DRAFT,
    finalPath: FINAL,
    pythonExecutable:
      "/Users/zhangjintong/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3",
    integrityValidatorPath: path.join(
      SKILL_DIR,
      "container_tools/inspect_presentation_package_integrity.py",
    ),
    layoutValidatorPath: path.join(
      SKILL_DIR,
      "container_tools/inspect_presentation_layout_geometry.py",
    ),
    layoutArgs: [
      "--expected-slide-size-emu",
      "12192000,6858000",
      "--validate-bullet-geometry",
      "--validate-heading-fit",
    ],
    requiredNativeTableOwnerSlides: [],
    fontPolicy: { basis: "design", families: [FONT] },
    verifyArtifactToolImport: true,
    receiptPath: path.join(stagingDir, "AgentEvo_NLP_5min_EN_v2.validation.json"),
  });
  console.log(JSON.stringify(result, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
