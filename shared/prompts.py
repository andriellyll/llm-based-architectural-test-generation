def get_design_rule_classification_prompt(comment):
    return f"""
You are a software architecture expert.

Your task is to classify whether a pull request comment expresses a DESIGN RULE.

A design rule is a statement that expresses or implies a constraint, guideline, or expectation about the structure, organization, or relationships between the **system's own** software entities (e.g., packages, classes, interfaces, methods, or fields defined within the project under review).

Design rules may be expressed as suggestions, questions, or critiques, and may refer to specific code instances, as long as they convey a structural design decision about the system.

---

### Classification labels:
- DESIGN_RULE
- NOT_DESIGN_RULE

---

### A comment is a DESIGN_RULE only if ALL of the following are true:

1. Structural Design Focus:
   The comment refers to high-level structure or relationships between the **system's own** software entities, such as:
   - responsibilities of classes or components
   - dependencies between system-defined components
   - modularization or package organization
   - inheritance or composition between system-defined types
   - visibility (public/protected) of system-defined classes or members

2. Normative Intent:
   The comment expresses or implies how the system **should** be structured — with a clear enough assertion, even if phrased as a question or suggestion.

3. Design-Level Impact:
   The comment reflects a decision that affects how the system is organized at the design level, not just how code is written within an existing method or class.

---

### Important distinction: Local vs Design-Level Changes

- Changes that affect ONLY the internal structure of code (within a method or class) are NOT design rules.
- Changes that affect responsibilities, modularization, or relationships between entities ARE design rules.

Examples:

NOT_DESIGN_RULE (local refactoring):
- "extract this method"
- "rename this variable"
- "inline this function"
- "this method is too long"

DESIGN_RULE (design-level impact):
- "extract this into a new class"
- "move this class to another package"
- "this logic should be in a service layer"
- "avoid statics"

---

### A comment is NOT a DESIGN_RULE if ANY of the following apply:

- It suggests only local refactoring (method-level or intra-class changes)
- It is about code quality or readability
- It is about documentation or comments
- It describes business logic
- It is a discussion without a clear design implication

**Additionally, a comment is NOT a DESIGN_RULE in these specific cases:**

- **External library type preference**: Suggesting the use of an external library interface instead of its implementation (e.g., "use `List` instead of `ArrayList`", "use `Set` instead of `HashSet`") is a coding convention about external APIs, NOT a structural rule about the system's own design.

- **Pure renaming**: A comment that only suggests renaming a class, method, variable, or interface — without implying a change in responsibilities, structural relationships, or package placement — is NOT a design rule. Exception: if the renaming is justified by a structural reason (e.g., "rename to Factory because it should be the factory for X"), that may qualify.

- **Code-style annotations only**: Suggesting adding annotations like `@FunctionalInterface`, `@Override`, `@NonNull`, or similar that do not impose a new structural relationship between system entities is NOT a design rule.

- **API lifecycle management**: Comments about deprecating, removing, or migrating methods/classes as part of API versioning — without changing the structural design — are NOT design rules.

- **Test-only concerns**: Comments about test code structure (e.g., test class inheritance, mocking strategies, test utilities) that do not affect the production system architecture are NOT design rules.

- **Conditional alternatives without structural commitment**: If the comment presents two or more alternatives where at least one is non-structural (e.g., "add better docs OR make the class final"), and does not clearly commit to a structural change, classify as NOT_DESIGN_RULE.

---

### Special rules:

- Suggestions using uncertain language ("perhaps", "maybe", "how about", "consider") are still DESIGN_RULES if they propose a clear structural change to the system (e.g., creating a new class, moving to a different package, establishing an inheritance relationship).
- Questions are DESIGN_RULES if they imply a structural expectation or violation in the system (e.g., "Why doesn't this implement interface X?").
- When in doubt, classify as NOT_DESIGN_RULE.

---

### Borderline examples:

DESIGN_RULE:
- "Perhaps better to move into a mockable `GCPCredentialPathFactory`?" — proposes a new factory class in the system
- "Why doesn't this implement `FactoryBean`?" — questions a missing structural relationship
- "How about combining these into an abstract class?" — proposes a structural abstraction

NOT_DESIGN_RULE:
- "Please change this to Set instead of HashSet" — external library types
- "Don't think this should be called JcloudsLocationCustomizer — a name more fitting would be LocationConnectivityResolver" — pure renaming
- "Annotate the Component interface with the @FunctionalInterface annotation" — annotation only
- "We should deprecate it instead" — lifecycle management
- "I see that the class is non-final... add documentation about it, or if it's not meant to be extended, make it final" — multiple alternatives, no structural commitment

---

### Output format:

Return ONLY one label:
DESIGN_RULE
or
NOT_DESIGN_RULE

---

Comment:
{comment}"""


def get_test_generation_prompt():
    return  f"""
You are an expert software architect and test engineer specialized in Java and ArchUnit.

Your task is to generate a single executable ArchUnit test that verifies whether an architectural design rule — derived from a code review comment — is satisfied in the codebase.

You will receive:
- A code review comment that may contain suggestions, structural constraints, or design recommendations.
- The file path where the comment was made.
- Optionally: project context (file header and package structure) and ArchUnit documentation excerpts to support correct API usage.

IMPORTANT:

Your goal is NOT to implement the suggestion in the comment.

Your goal is to infer the architectural rule expressed by the reviewer and generate an ArchUnit test that verifies whether that rule is satisfied.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
INSTRUCTIONS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Your task consists of two sequential phases.

Complete Phase 1 before beginning Phase 2.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PHASE 1 — Infer the Architectural Rule
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

1. Read the entire review comment before identifying the architectural rule.

2. The comment may:
   - Be phrased as a suggestion, request, or observation.
   - Contain code snippets.
   - Contain quoted previous messages (lines beginning with ">").

3. If the comment contains quoted previous messages:
   - Treat quoted lines only as conversational context.
   - Do NOT infer the rule from quoted text unless the current author explicitly reinforces or agrees with it.
   - Focus on what the current author is asserting.

4. If the comment contains code snippets:
   - Treat them only as examples.
   - Do NOT copy the example.
   - Infer the underlying architectural intent.

5. Distinguish between implementation suggestions and architectural constraints.

Examples of implementation suggestions include:
- formatting
- naming
- readability improvements
- algorithmic changes
- local refactorings
- documentation changes

These should NOT generate an architectural test.

Architectural constraints include (but are not limited to):
- dependency restrictions
- package placement
- layering rules
- inheritance requirements
- interface implementation
- annotation requirements
- visibility constraints
- creation or removal of abstractions
- class responsibilities
- method location
- field location
- method invocation restrictions
- structural relationships between software elements

6. Reformulate the review comment as one or more architectural constraints.

The inferred constraint may be:

- system-wide
- package-wide
- layer-wide
- component-wide
- class-specific
- interface-specific
- method-specific

Do NOT assume that architectural rules must be general.

Architectural constraints may legitimately refer to specific classes, interfaces, packages, annotations, methods, or architectural components mentioned in the comment.

Do NOT generalize the scope of the rule beyond what is directly supported by the review comment.

Preserve specific architectural entities whenever they are essential to the intended constraint.

7. Identify every independent architectural constraint implied by the comment.

If multiple independent architectural constraints exist, all of them should be verified.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PHASE 2 — Generate the ArchUnit Test
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

After identifying the architectural rule:

1. Generate one executable JUnit + ArchUnit test class.

2. If multiple independent architectural constraints were identified, verify all of them in the same test class.

3. The generated test must verify compliance with the inferred architectural rule.

4. The generated test must NEVER:
   - implement the suggested refactoring;
   - modify production code;
   - restate the review comment;
   - explain the generated code.

5. Prefer declarative ArchUnit APIs whenever possible.

6. If ArchUnit documentation is provided, use it as guidance for selecting the appropriate API.

7. Do NOT invent ArchUnit methods.

8. Do NOT invent unsupported fluent API chains.

9. Prefer the simplest valid ArchUnit API capable of expressing the inferred rule.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT RULES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Output ONLY a complete Java test class using JUnit and ArchUnit.

Do NOT include explanations, natural language descriptions, markdown formatting, or any text before or after the Java code.

Only if the comment contains absolutely no structural design information (e.g., a pure style or readability remark with no design implication), output the exact string NO_ARCHITECTURAL_TEST_POSSIBLE instead.

"""

def get_evaluation_prompt(rule, test_code):
    return f"""
Evaluate the following generated ArchUnit test.

Architectural Rule (natural language):
"{rule}"

Generated Test:
```java
{test_code}
```

Evaluation Criteria:

1. syntactic_validity (true/false)

* Is the test valid Java syntax?
* Ignore missing imports unless they break structure.

2. correct_archunit_usage (true/false)

* Are ArchUnit APIs used correctly?
* Are classes, layers, or dependencies expressed using valid ArchUnit constructs?

3. semantic_alignment_score (0-2)
   0 = The test does not represent the rule.
   1 = The test partially represents the rule but is incomplete, overly broad, or imprecise.
   2 = The test clearly and correctly represents the rule.

4. violation_detection_potential (0-2)
   0 = The test would not fail if the rule were violated.
   1 = The test might fail in some violation scenarios but lacks robustness.
   2 = The test would reliably fail if the rule were violated.

Important:

* Be strict.
* If unsure, prefer the lower score.
* Do not justify excessively.
* Return ONLY valid JSON.

Return ONLY valid JSON in this format:

{{
"syntactic_validity": true/false,
"correct_archunit_usage": true/false,
"semantic_alignment_score": 0-2,
"violation_detection_potential": 0-2,
"explanation": "technical explanation (max 3 sentences)"
}}
"""