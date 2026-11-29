import { assertEquals } from "$std/assert/mod.ts";
import {
  choosePersonalReference,
  personalGalleryImages,
  personalImageDownloadName,
} from "../utils/personalImages.ts";
import type { PersonalChat, PersonalMessage } from "../utils/personalClient.ts";

const row = (
  id: string,
  role: PersonalMessage["role"],
  images: string[],
): PersonalMessage => ({ id, role, images, createdAt: 0, text: "" });

Deno.test("gallery lists actual images from the current chat, including repeated and older compacted images", () => {
  const chat: PersonalChat = {
    id: "chat:one",
    messages: [
      row("one", "user", ["img:existing"]),
      row("two", "assistant", ["img:new"]),
      row("three", "user", ["img:existing", "img:new", "file:ignore"]),
    ],
    compaction: { through: "two", summary: "Test", keep: 1000 },
    attachments: {
      "img:existing": {
        kind: "image",
        caption: "",
        people: [],
        name: "vorlage.png",
        state: "ready",
      },
      "img:orphan": {
        kind: "image",
        caption: "",
        people: [],
        name: "andere",
        state: "ready",
      },
    },
  };
  assertEquals(personalGalleryImages(chat), [
    { id: "img:new", name: "Erzeugtes Bild", kind: "generated" },
    { id: "img:existing", name: "vorlage.png", kind: "uploaded" },
  ]);
  assertEquals(personalGalleryImages({ id: "chat:two", messages: [] }), []);
});

Deno.test("multiple references share the upload limit and never replace a previously selected image", () => {
  const two = choosePersonalReference(["img:one"], "img:two", true, 1);
  assertEquals(two, ["img:one", "img:two"]);
  assertEquals(choosePersonalReference(two, "img:three", true, 1), two);
  assertEquals(choosePersonalReference(two, "img:two", true), two);
  assertEquals(choosePersonalReference(two, "img:one", false), ["img:two"]);
  assertEquals(
    personalImageDownloadName("img:abc", "Erzeugtes Bild"),
    "buddy-abc.jpg",
  );
  assertEquals(
    personalImageDownloadName("img:def", "vorlage.png"),
    "vorlage.jpg",
  );
});
