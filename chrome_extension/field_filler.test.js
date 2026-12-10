const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class FakeElement {
  constructor(attributes = {}) {
    this.attributes = attributes;
    this.labels = [];
    this.disabled = false;
    this.readOnly = false;
    this.isContentEditable = false;
    this.id = attributes.id || "";
    this.name = attributes.name || "";
    this.textContent = "";
  }

  getAttribute(name) {
    return this.attributes[name] ?? null;
  }

  getBoundingClientRect() {
    return { width: 100, height: 24 };
  }

  dispatchEvent() {}
  focus() {}
}

class FakeInput extends FakeElement {}
class FakeTextarea extends FakeElement {}

for (const ElementType of [FakeInput, FakeTextarea]) {
  Object.defineProperty(ElementType.prototype, "value", {
    get() { return this._value || ""; },
    set(value) { this._value = value; },
  });
}

function loadFieldFiller(elements) {
  const context = {
    chrome: {
      action: { onClicked: { addListener() {} } },
      tabs: { onRemoved: { addListener() {} } },
      runtime: { onMessage: { addListener() {} } },
    },
    document: {
      querySelectorAll: () => elements,
      getElementById: () => null,
    },
    HTMLInputElement: FakeInput,
    HTMLTextAreaElement: FakeTextarea,
    Event: class {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(`${__dirname}/background.js`, "utf8"), context);
  return context.fillDescriptionField;
}

test("fills the description and caller phone field, not a case number", () => {
  const description = new FakeTextarea({ placeholder: "Incident Description" });
  const phone = new FakeInput({ placeholder: "Phone Number" });
  const caseNumber = new FakeInput({ placeholder: "Case Number" });
  const fill = loadFieldFiller([description, phone, caseNumber]);

  const result = fill("Caller reports a road accident.", "9812345678", null, null);

  assert.equal(result.ok, true);
  assert.equal(description.value, "Caller reports a road accident.");
  assert.equal(phone.value, "9812345678");
  assert.equal(caseNumber.value, "");
});

test("asks which caller-number field to use when multiple match", () => {
  const description = new FakeTextarea({ placeholder: "Description" });
  const phone = new FakeInput({ placeholder: "Phone Number" });
  const callerNumber = new FakeInput({ "aria-label": "Caller Number" });
  const fill = loadFieldFiller([description, phone, callerNumber]);

  const result = fill("Description draft.", "9812345678", null, null);

  assert.equal(result.numberChoices.length, 2);
  assert.equal(description.value, "");
  assert.equal(phone.value, "");
  assert.equal(callerNumber.value, "");
});
