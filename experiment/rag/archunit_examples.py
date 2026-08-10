"""
Store of real ArchUnit example rules extracted from the official
TNG/ArchUnit-Examples repository (example-junit5 module).

Each entry maps a rule name (the @ArchTest field name in the original source)
to its code snippet — the ArchRule definition plus the imports it needs.
Used by the agent's search_archunit_examples tool.
"""

from __future__ import annotations

# Each value: (source_file, imports_block, rule_code)
_STORE: dict[str, tuple[str, str, str]] = {

    # ── CodingRulesTest ────────────────────────────────────────────────────

    "no_access_to_standard_streams": (
        "CodingRulesTest.java",
        "import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_ACCESS_STANDARD_STREAMS;",
        "ArchRule rule = NO_CLASSES_SHOULD_ACCESS_STANDARD_STREAMS;",
    ),
    "no_generic_exceptions": (
        "CodingRulesTest.java",
        "import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_THROW_GENERIC_EXCEPTIONS;",
        "ArchRule rule = NO_CLASSES_SHOULD_THROW_GENERIC_EXCEPTIONS;",
    ),
    "no_java_util_logging": (
        "CodingRulesTest.java",
        "import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_JAVA_UTIL_LOGGING;",
        "ArchRule rule = NO_CLASSES_SHOULD_USE_JAVA_UTIL_LOGGING;",
    ),
    "no_jodatime": (
        "CodingRulesTest.java",
        "import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_JODATIME;",
        "ArchRule rule = NO_CLASSES_SHOULD_USE_JODATIME;",
    ),
    "no_field_injection": (
        "CodingRulesTest.java",
        "import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_FIELD_INJECTION;",
        "ArchRule rule = NO_CLASSES_SHOULD_USE_FIELD_INJECTION;",
    ),
    "loggers_should_be_private_static_final": (
        "CodingRulesTest.java",
        """\
import java.util.logging.Logger;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.fields;""",
        """\
ArchRule rule = fields()
        .that().haveRawType(Logger.class)
        .should().bePrivate()
        .andShould().beStatic()
        .andShould().beFinal()
        .because("we agreed on this convention");""",
    ),

    # ── LayerDependencyRulesTest ───────────────────────────────────────────

    "services_should_not_access_controllers": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
// 'access' catches field accesses and method calls only
ArchRule rule = noClasses().that().resideInAPackage("..service..")
        .should().accessClassesThat().resideInAPackage("..controller..");""",
    ),
    "persistence_should_not_access_services": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
ArchRule rule = noClasses().that().resideInAPackage("..persistence..")
        .should().accessClassesThat().resideInAPackage("..service..");""",
    ),
    "services_should_only_be_accessed_by_controllers_or_other_services": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes().that().resideInAPackage("..service..")
        .should().onlyBeAccessed().byAnyPackage("..controller..", "..service..");""",
    ),
    "services_should_only_access_persistence_or_other_services": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes().that().resideInAPackage("..service..")
        .should().onlyAccessClassesThat().resideInAnyPackage("..service..", "..persistence..", "java..");""",
    ),
    "services_should_not_depend_on_controllers": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
// 'dependOn' is broader than 'access': catches fields, parameters, return types, extends, implements
ArchRule rule = noClasses().that().resideInAPackage("..service..")
        .should().dependOnClassesThat().resideInAPackage("..controller..");""",
    ),
    "services_should_only_be_depended_on_by_controllers_or_other_services": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes().that().resideInAPackage("..service..")
        .should().onlyHaveDependentClassesThat().resideInAnyPackage("..controller..", "..service..");""",
    ),
    "services_should_only_depend_on_persistence_or_other_services": (
        "LayerDependencyRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes().that().resideInAPackage("..service..")
        .should().onlyDependOnClassesThat().resideInAnyPackage("..service..", "..persistence..", "java..", "javax..");""",
    ),

    # ── DaoRulesTest ──────────────────────────────────────────────────────

    "DAOs_must_reside_in_a_dao_package": (
        "DaoRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes().that().haveNameMatching(".*Dao")
        .should().resideInAPackage("..dao..")
        .as("DAOs should reside in a package '..dao..'");""",
    ),
    "entities_must_reside_in_a_domain_package": (
        "DaoRulesTest.java",
        """\
import javax.persistence.Entity;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;""",
        """\
ArchRule rule = classes().that().areAnnotatedWith(Entity.class)
        .should().resideInAPackage("..domain..")
        .as("Entities should reside in a package '..domain..'");""",
    ),
    "only_DAOs_may_use_the_EntityManager": (
        "DaoRulesTest.java",
        """\
import javax.persistence.EntityManager;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;""",
        """\
ArchRule rule = noClasses().that().resideOutsideOfPackage("..dao..")
        .should().accessClassesThat().areAssignableTo(EntityManager.class)
        .as("Only DAOs may use the EntityManager");""",
    ),
    "DAOs_must_not_throw_SQLException": (
        "DaoRulesTest.java",
        """\
import java.sql.SQLException;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noMethods;""",
        """\
ArchRule rule = noMethods().that().areDeclaredInClassesThat().haveNameMatching(".*Dao")
        .should().declareThrowableOfType(SQLException.class);""",
    ),

    # ── NamingConventionTest ───────────────────────────────────────────────

    "controllers_should_be_suffixed": (
        "NamingConventionTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
// Adapt: replace resideInAPackage / areAssignableTo selectors to match your naming scheme
ArchRule rule = classes()
        .that().resideInAPackage("..controller..")
        .should().haveSimpleNameEndingWith("Controller");""",
    ),
    "classes_named_controller_should_be_in_a_controller_package": (
        "NamingConventionTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;",
        """\
ArchRule rule = classes()
        .that().haveSimpleNameContaining("Controller")
        .should().resideInAPackage("..controller..");""",
    ),

    # ── InterfaceRulesTest ─────────────────────────────────────────────────

    "interfaces_should_not_have_names_ending_with_the_word_interface": (
        "InterfaceRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
ArchRule rule = noClasses().that().areInterfaces().should().haveNameMatching(".*Interface");""",
    ),
    "interfaces_should_not_have_simple_class_names_containing_the_word_interface": (
        "InterfaceRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
ArchRule rule = noClasses().that().areInterfaces().should().haveSimpleNameContaining("Interface");""",
    ),
    "interfaces_must_not_be_placed_in_implementation_packages": (
        "InterfaceRulesTest.java",
        "import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;",
        """\
ArchRule rule = noClasses().that().resideInAPackage("..impl..").should().beInterfaces();""",
    ),

    # ── CyclicDependencyRulesTest ──────────────────────────────────────────

    "no_cycles_by_method_calls_between_slices": (
        "CyclicDependencyRulesTest.java",
        "import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;",
        """\
// Replace the package pattern to match your top-level package slicing
ArchRule rule = slices().matching("com.example.(*)..").should().beFreeOfCycles();""",
    ),
    "no_cycles_in_simple_scenario": (
        "CyclicDependencyRulesTest.java",
        "import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;",
        """\
ArchRule rule = slices().matching("com.example.(*)..").namingSlices("$1").should().beFreeOfCycles();""",
    ),

    # ── LayeredArchitectureTest ────────────────────────────────────────────

    "layer_dependencies_are_respected": (
        "LayeredArchitectureTest.java",
        "import static com.tngtech.archunit.library.Architectures.layeredArchitecture;",
        """\
// Replace package patterns with your actual layer packages
ArchRule rule = layeredArchitecture().consideringAllDependencies()
        .layer("Controllers").definedBy("com.example.controller..")
        .layer("Services").definedBy("com.example.service..")
        .layer("Persistence").definedBy("com.example.persistence..")
        .whereLayer("Controllers").mayNotBeAccessedByAnyLayer()
        .whereLayer("Services").mayOnlyBeAccessedByLayers("Controllers")
        .whereLayer("Persistence").mayOnlyBeAccessedByLayers("Services");""",
    ),

    # ── OnionArchitectureTest ──────────────────────────────────────────────

    "onion_architecture_is_respected": (
        "OnionArchitectureTest.java",
        "import static com.tngtech.archunit.library.Architectures.onionArchitecture;",
        """\
ArchRule rule = onionArchitecture()
        .domainModels("..domain.model..")
        .domainServices("..domain.service..")
        .applicationServices("..application..")
        .adapter("cli", "..adapter.cli..")
        .adapter("persistence", "..adapter.persistence..")
        .adapter("rest", "..adapter.rest..");""",
    ),

    # ── ControllerRulesTest ────────────────────────────────────────────────

    "controllers_should_only_call_secured_methods": (
        "ControllerRulesTest.java",
        """\
import com.tngtech.archunit.base.DescribedPredicate;
import com.tngtech.archunit.core.domain.JavaMember;
import static com.tngtech.archunit.core.domain.properties.CanBeAnnotated.Predicates.annotatedWith;
import static com.tngtech.archunit.lang.conditions.ArchPredicates.are;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;""",
        """\
// Controllers may only call methods that are also in a controller package or are @Secured
ArchRule rule = classes().that().resideInAPackage("..controller..")
        .should().onlyCallMethodsThat(are(annotatedWith(Secured.class)));""",
    ),
}


def list_names() -> list[str]:
    """Return all available example rule names."""
    return sorted(_STORE.keys())


def get_code(name: str) -> str | None:
    """Return a formatted code snippet for the given rule name, or None if not found."""
    entry = _STORE.get(name)
    if entry is None:
        return None
    source_file, imports, rule_code = entry
    return (
        f"// Source: {source_file}\n\n"
        f"// Imports:\n{imports}\n\n"
        f"// Rule:\n{rule_code}"
    )


# Pre-formatted list for use in the tool description
NAMES_FOR_TOOL_DESCRIPTION = "\n".join(f"  - {name}" for name in list_names())
