import { writeZip } from "../utils/docx.ts";
import {
  deckToPptx,
  paragraphsText,
  pptxToDeck,
  type ShapeElement,
} from "../utils/pptx.ts";

function assert(value: unknown, message: string): asserts value {
  if (!value) throw new Error(message);
}

/** A non-personal 1280×720 Office fixture with explicit cells and a tiny footer. */
Deno.test("PPTX keeps cell geometry, rows, text sizes and zero insets", async () => {
  const a = "http://schemas.openxmlformats.org/drawingml/2006/main";
  const p = "http://schemas.openxmlformats.org/presentationml/2006/main";
  const r =
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const cell = (text: string, fill: string, attrs = "", color = "FFFFFF") =>
    `<a:tc ${attrs}><a:txBody><a:bodyPr/><a:lstStyle/><a:p>
      <a:pPr><a:defRPr sz="2000" b="1"><a:solidFill><a:srgbClr val="${color}"/></a:solidFill></a:defRPr></a:pPr>
      <a:r><a:t>${text}</a:t></a:r></a:p></a:txBody>
      <a:tcPr marL="171450" marR="171450" marT="152400" marB="152400" anchor="ctr">
      <a:lnR w="9525"><a:solidFill><a:srgbClr val="CEDAE3"/></a:solidFill></a:lnR>
      <a:solidFill><a:srgbClr val="${fill}"/></a:solidFill></a:tcPr></a:tc>`;
  const enc = new TextEncoder();
  const bytes = await writeZip(
    Object.entries({
      "ppt/presentation.xml":
        `<p:presentation xmlns:p="${p}" xmlns:r="${r}"><p:sldIdLst><p:sldId r:id="rId1"/></p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/></p:presentation>`,
      "ppt/_rels/presentation.xml.rels":
        '<Relationships><Relationship Id="rId1" Target="slides/slide1.xml" Type="slide"/></Relationships>',
      "ppt/slides/slide1.xml": `<p:sld xmlns:p="${p}" xmlns:a="${a}">
      <p:cSld><p:spTree><p:graphicFrame>
        <p:xfrm><a:off x="685800" y="2095500"/><a:ext cx="10820400" cy="2238375"/></p:xfrm>
        <a:graphic><a:graphicData><a:tbl>
        <a:tblPr firstRow="0"/><a:tblGrid><a:gridCol w="3048000"/><a:gridCol w="3886200"/><a:gridCol w="3886200"/></a:tblGrid>
        <a:tr h="609600">${cell("Eintrag", "214C6C")}${
        cell("Zweck", "214C6C")
      }${cell("Folge", "214C6C")}</a:tr>
        <a:tr h="1628775">${
        cell("Zwei Spalten", "FFFFFF", 'gridSpan="2"', "262626")
      }${cell("", "FFFFFF", 'hMerge="1"')}${
        cell("Beispiel", "F1F6FA", "", "262626")
      }</a:tr>
        </a:tbl></a:graphicData></a:graphic></p:graphicFrame>
        <p:sp><p:spPr><a:xfrm><a:off x="685800" y="6267450"/><a:ext cx="10287000" cy="295275"/></a:xfrm></p:spPr>
        <p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0"/><a:lstStyle/><a:p>
          <a:pPr><a:lnSpc><a:spcPct val="110000"/></a:lnSpc></a:pPr>
          <a:r><a:rPr sz="1700"/><a:t>Dieser Satz bleibt sichtbar.</a:t></a:r>
        </a:p></p:txBody></p:sp>
      </p:spTree></p:cSld></p:sld>`,
    }).map(([name, text]) => ({ name, data: enc.encode(text) })),
  );
  const deck = await pptxToDeck(bytes);
  const elements = deck.slides[0].elements;
  const cells = elements.filter((element): element is ShapeElement =>
    element.kind === "shape" && !!element.cellBorders
  );
  assert(
    cells.length === 5,
    "cell grid was lost or merged continuation was duplicated",
  );
  const [first, second, third, merged, last] = cells;
  assert(
    first.fill === "#214c6c" && first.cellBorders?.right?.color === "#cedae3",
    "cell paint lost",
  );
  assert(
    first.paragraphs?.[0].runs[0].color === "#ffffff" &&
      first.paragraphs[0].runs[0].size === 15,
    "inherited text format lost",
  );
  assert(
    first.w === 240 && Math.abs(first.h - 48) < 0.1 && first.y === 165,
    "source table not fitted proportionally",
  );
  assert(
    second.x === first.x + first.w && third.x === second.x + second.w,
    "cells not arranged in columns",
  );
  assert(
    merged.w === first.w + second.w && last.x === third.x,
    "merged region not retained",
  );
  assert(
    last.fill === "#f1f6fa" && first.textLayout?.insets[3] === 13.5,
    "fill or cell margin missing",
  );
  const footer = elements.find((element) => element.kind === "text");
  assert(
    footer?.paragraphs[0].runs[0].size === 12.75 &&
      footer.textLayout?.insets.every((inset) => inset === 0),
    "footer clipping regression",
  );
  assert(
    footer.paragraphs[0].lineSpacing &&
      "ratio" in footer.paragraphs[0].lineSpacing &&
      footer.paragraphs[0].lineSpacing.ratio === 1.1,
    "explicit line spacing lost",
  );

  const roundTrip = await pptxToDeck(await deckToPptx(deck));
  assert(
    roundTrip.slides[0].elements.length === elements.length,
    "export loses editable cell geometry",
  );
  const exported = roundTrip.slides[0].elements.at(-1);
  assert(
    exported?.kind === "text" &&
      paragraphsText(exported.paragraphs) === "Dieser Satz bleibt sichtbar." &&
      exported.textLayout?.insets.every((inset) => inset === 0),
    "export loses text or insets",
  );
});
