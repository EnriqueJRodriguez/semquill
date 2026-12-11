# User guide

This guide describes SemQuill, workspace by workspace. To install it
and to run the examples, see the [README](../README.md).

*Help → About SemQuill…* shows the version, the licence and the repository address.

## 1. Projects and profiles

**Creating a project.** Choose *File → New project…* (Ctrl+N), then:
- choose a UTF-8 text document;
- choose an annotation profile:
  - the built-in **basic semantic profile**: people, places, organisations,
    events, names, dates and a few relations; it is meant as an example;
  - or a **profile prepared for the project**, as a package (`.zip`), for
    example:
    - `configurations/mckg/mckg-profile.zip` (medieval charters);
    - `configurations/publications/publications-profile.zip` (scholarly publications).

**The profile defines what can be annotated:**
- the entity, property and relation types;
- which entity types each property or relation accepts;
- which entity types may exist without a mention;
- how identifiers are made.

Nothing is deduced from labels, TEI elements or the mapping.

**Saving and opening.** Use *File → Save project* or *Save project as…*, and *Open
project…*. A project is a directory; it keeps its own copy of the profile, the
mapping and the shapes.

## 2. Annotating entities, properties and relations

The **Annotate** workspace has three resizable zones:
- the **entity explorer**: search, filter by type; F9 hides it;
- the **text**;
- the **panel** *Entities | Properties | Relations* (Alt+1–3).

**Entities.**
- **Create one:** select a passage, then choose **Create entity** in the yellow
  selection bar, the context menu, or Ctrl+E.
  - **Name and identifier:** the name is proposed from the passage, and an
    identifier such as `#person-1` is generated.
  - **Result:** the entity is selected and its card opens.
- **Add another mention:** select it and choose **Link to entity** (Ctrl+L).
- **An entity the text implies but does not name** (for example a transaction): use
  *Annotate → New entity without mention…* (Ctrl+Shift+E). It is offered only for the
  types the profile allows. No passage is invented.
- **The card shows:**
  - properties, relations (outgoing and incoming) and mentions, each with its
    evidence;
  - *Rename* and *Delete entity…*; the dependents are listed before anything is
    deleted;
  - *Change identifier…* under *Identifier ▸*.

**Properties.** On the card choose *Add property*, or select the passage of the value
and choose *Add property* (Ctrl+Shift+P).
- **Owner:** the entity is preselected, and only the property types the profile
  allows for it are offered.
- **Normalised values:** values such as a date's normalised form (`1348-05-29`) are
  entered on the entity's card (*Normalised date: not defined*). They are kept apart
  from the passage and are never computed by the application.
- **Regularised forms:** where the profile allows it (in the MCKG profile: places,
  occupations, offices and name parts), you can record how a passage is regularised,
  e.g. *Teresa* for *Taresa* or *Oriz* for *oriz*:
  - for an entity, click *Regularised form: not defined* on its card and type the form;
  - for a property, type it in *Regularised form (optional)* when adding the property,
    or click the property in the list to edit it.

  The passage as written is never changed: the TEI keeps both
  (`<choice><orig>Taresa</orig><reg>Teresa</reg></choice>`), and the mapping decides
  which form goes to RDF. Leave the field empty to remove the form.
- **Numbers written in words:** to record the value of an amount such as *quaraenta e
  tres*, open the advanced editor (Alt+4), choose *Text markup* → *Number*, select the
  words of the number inside the price passage, type the value in digits (`43`) and
  press the button to annotate. Words are refused; the value is never computed.

**Relations.** On the card choose *Create relation* (Ctrl+Shift+R).
- **Choosing:** choose the relation and the object (the list is searchable). Only the
  relations allowed between the two entity types are offered.
- **Evidence:** the evidence is the passage that mentions both, or the selected
  passage (*Use selected passage*).
- **Missing object:** if the object does not exist yet, *Create entity…* creates it
  and comes back to the relation.
- **Dragging:** dragging an entity onto another in the explorer opens the same form.
  Nothing is created until you confirm.
- **One direction only:** a relation is stated only in the direction you record. For
  example, *Father* does not create *Child*; to state the other direction, annotate
  it.

**Overlapping passages.** Passages that cross other annotations are accepted; the TEI
export keeps them in a stand-off list.

**Checking the model.** *Annotate → Check annotation model…* lists problems, each with
its reason and consequences:
- entities without identifiers;
- relations to missing entities;
- types not allowed by the profile;
- cardinalities.

**The advanced editor.** *Annotate → Advanced editor (TEI annotations, text markup)*
(Alt+4) edits annotations as TEI elements with their attributes, and holds the text
markup types. Projects whose profile declares no annotation categories (a TEI profile
without entities, properties or relations) are edited there; the application shows a
notice and does not reinterpret their annotations. New projects always use a categorised
profile.

## 3. Exporting TEI and RDF

The **Export** workspace has one route per format.

**TEI XML.**
1. *Generate and validate TEI* reports, separately:
   - **validity** against the profile's schema;
   - **conservation** of every annotation.
2. *Save TEI XML…* writes the file.

The schema is a subset of TEI bundled with the application. Validity against it is not
a claim of conformance to the full TEI P5 schema.

**RDF / Turtle.**
1. **Configure.**
   - *Choose mapping…* selects the mapping JSON.
   - *Choose shapes…* selects the SHACL shapes; they are optional.
   - *View or edit mapping…* opens the mapping editor (also under *Configuration*).
2. **Generate and validate RDF.** It:
   - regenerates the TEI if needed;
   - generates the RDF;
   - reports the mapping coverage;
   - validates with SHACL, when shapes are configured.
3. **Save Turtle…** writes the file.

**What the results report.**
- **Coverage** reports, for each annotation, whether it was transformed, selected
  without output, or had no rule; it also reports unresolved references. An
  annotation without a rule stays in the project and in the TEI; it just produces no
  RDF.
- **Traceability** gives the share of triples with recorded provenance. In *RDF
  triples*, selecting a triple shows the annotations and evidence it comes from.
- **SHACL conformance** is not agreement with a reference graph.

**Stale results.** After any change to the annotations, the mapping or the shapes,
earlier results are marked stale and are not shown as current.

## 4. Working with validation results

The **Validation** tab shows the outcome of each validation:
- **Summary:** a summary line, for example “SHACL validation: 1 violation”;
- **Results:** a table with one row per result;
- **Inspector:** opens when you select a row.

**Freshness and verdict are shown separately.**
- **Freshness:** a report is *current*, *stale*, *missing* or *failed*.
- **Verdict:** only a current report has a verdict (*conforms* / *does not conform*).
  A SHACL validation that cannot run is reported as a problem to fix first.

**The inspector.**
- **Explanation:** it explains the result in plain language, for `sh:minCount`,
  `sh:maxCount`, `sh:datatype`, `sh:class`, `sh:nodeKind` and `sh:pattern` when the
  shape gives enough information. Otherwise it shows SHACL's own message.
- **Affected resource:** it names the affected resource and property.
- **Technical details:** the original message, severity, focus node, path, value,
  constraint component and source shape, and the shape's triples as Turtle.

**From a violation to the source.** *Documentary origin* lists where the result comes
from, through provenance:
- the passage;
- the annotation type;
- the TEI element;
- the mapping rule.

A violation about a *missing* property is traced through the RDF resource. Values that
provenance does not record are left empty, never guessed.

**Repair guidance.**
- **What is highlighted:** when the active mapping makes it possible, the annotation
  field related to a missing value is highlighted.
- **Corrections are made by the researcher:** the guidance points to annotations,
  mapping rules and fields; the correction itself is a scholarly decision, made in the
  annotations, the mapping or the shapes.
- **Verified change:** after you fill exactly the highlighted field, regenerate and
  validate. A *verified change* is shown when the new value is in the RDF and the
  result is gone.

## 5. Customising TEI profiles

*Profiles → Duplicate and customise current profile…* edits a copy of the active
profile. You can:
- set the profile's identifier, name, description and version;
- add, rename and describe annotation types;
- choose the schema among the TEI subsets bundled with the application;
- choose each type's TEI element from the catalogue verified for that schema;
- decide which of the attributes supported by the catalogue (such as `@ref`, `@when`,
  `@type`) are offered and which are required.

**Fixed values.**
- **What it is:** `@type` may be given a *fixed value*, written on every annotation
  of the type. *Person mention* can thus be `<rs type="person">`.
- **In a mapping:** a rule can select that value
  (`"match": {"attribute": "type", "equals": "person"}`). Every matching rule
  applies.

Only the elements, attributes and constructions of the catalogue are offered; the
editor lists other constructions as unavailable, with the reason.

**Checks.** *Check profile* reports separately:
- configuration;
- construction;
- schema compatibility;
- representative validation.

**Packages.**
- **Applying:** *Apply to project* activates the profile.
- **Exporting:** *Export package…* writes a ZIP (`profile.json`, `schema.rng`,
  `README.md`).
- **Importing:** *Profiles → Import profile package…* accepts:
  - that ZIP;
  - a profile JSON whose schema lies beside it;
  - that schema.

  The import is checked completely before anything changes.
- **Protection of existing annotations:** a profile cannot replace the active one if
  existing annotations would be dropped or reinterpreted.

Categorised profiles (entity, property and relation types) are prepared as files;
their format is described in the [technical reference](technical-reference.md#22-the-profiles-annotation-contract).
The audit behind the supported constructions is in
[`tei-profile-capabilities.md`](tei-profile-capabilities.md).
