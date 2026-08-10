"""
Dynamic few-shot examples indexed by BERTopic cluster ID (1–18).

Each entry is a (design_rule, archunit_test) pair.
Sources marked with [repo] are adapted from real tests in the ArchUnit-Examples
repository (TNG/ArchUnit-Examples, example-junit5 module). Sources marked with
[custom] are original examples for clusters not covered by that repository.

Use get_example(topic_id) at generation time to select a contextually relevant
example instead of fixed generic ones.
"""

from __future__ import annotations

_EXAMPLES: dict[int, tuple[str, str]] = {

    # 1 — factory, subclasses, private, inheritance, protected
    # [repo] CodingRulesTest.loggers_should_be_private_static_final
    1: (
        "Logger fields should be private, static and final — we agreed on this convention.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import org.slf4j.Logger;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.fields;

public class LoggerFieldConventionTest {
    @Test
    public void loggers_should_be_private_static_final() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = fields()
                .that().haveRawType(Logger.class)
                .should().bePrivate()
                .andShould().beStatic()
                .andShould().beFinal()
                .because("we agreed on this convention");
        rule.check(classes);
    }
}""",
    ),

    # 2 — interface, impl, interfaces, api, default
    # [repo] InterfaceRulesTest.interfaces_must_not_be_placed_in_implementation_packages
    2: (
        "Interfaces must not be placed in implementation packages — only concrete classes belong in impl.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class InterfacePackagePlacementTest {
    @Test
    public void interfaces_must_not_be_placed_in_implementation_packages() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideInAPackage("..impl..")
                .should().beInterfaces();
        rule.check(classes);
    }
}""",
    ),

    # 3 — enum, filter, map, filters, type
    # [repo] RestrictNumberOfClassesWithACertainPropertyTest (adapted: containNumberOfElements)
    3: (
        "We are migrating away from the legacy filter — no new classes should implement it.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static org.hamcrest.Matchers.lessThanOrEqualTo;

public class LegacyFilterImplementorsTest {
    @Test
    public void no_new_classes_should_implement_legacy_filter() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = classes()
                .that().implement(LegacyFilter.class)
                .should().containNumberOfElements(lessThanOrEqualTo(1))
                .because("new classes should implement the new Filter interface instead");
        rule.check(classes);
    }
}""",
    ),

    # 4 — metrics, stream, kafka, spark, file
    # [custom] No matching example in ArchUnit-Examples for messaging/streaming infrastructure
    4: (
        "Domain classes must not directly depend on Kafka or any messaging infrastructure.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class DomainMessagingIsolationTest {
    @Test
    public void domain_should_not_depend_on_messaging_infrastructure() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideInAPackage("..domain..")
                .should().dependOnClassesThat().resideInAPackage("..kafka..");
        rule.check(classes);
    }
}""",
    ),

    # 5 — query, table, repository, dao, entity
    # [repo] DaoRulesTest.only_DAOs_may_use_the_EntityManager
    5: (
        "Only DAOs may use the EntityManager. Services and controllers must not access it directly.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import javax.persistence.EntityManager;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class EntityManagerAccessTest {
    @Test
    public void only_DAOs_may_use_the_EntityManager() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideOutsideOfPackage("..dao..")
                .should().accessClassesThat().areAssignableTo(EntityManager.class)
                .as("Only DAOs may use the EntityManager");
        rule.check(classes);
    }
}""",
    ),

    # 6 — bean, config, service, beans, configuration
    # [repo] LayerDependencyRulesTest.services_should_only_be_accessed_by_controllers_or_other_services
    6: (
        "Services should only be accessed by controllers or other services — not by persistence or any other layer.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;

public class ServiceAccessPolicyTest {
    @Test
    public void services_should_only_be_accessed_by_controllers_or_other_services() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = classes()
                .that().resideInAPackage("..service..")
                .should().onlyBeAccessed().byAnyPackage("..controller..", "..service..");
        rule.check(classes);
    }
}""",
    ),

    # 7 — auth, authentication, token, http, headers
    # [repo] SecurityTest.only_security_infrastructure_should_use_java_security
    7: (
        "Only the security infrastructure package should use java.security — we want one isolated cross-cutting concern.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;

public class SecurityInfrastructureIsolationTest {
    @Test
    public void only_security_infrastructure_should_use_java_security() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = classes()
                .that().resideInAPackage("java.security..")
                .should().onlyBeAccessed().byAnyPackage("..security..", "java.security..")
                .because("we want to have one isolated cross-cutting concern 'security'");
        rule.check(classes);
    }
}""",
    ),

    # 8 — exception, validator, retry, exceptions, validation
    # [repo] DaoRulesTest.DAOs_must_not_throw_SQLException
    8: (
        "DAOs must not throw SQLException — they should wrap it in a domain-specific exception.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import java.sql.SQLException;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noMethods;

public class DaoExceptionPolicyTest {
    @Test
    public void DAOs_must_not_throw_SQLException() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noMethods()
                .that().areDeclaredInClassesThat().haveNameMatching(".*Dao")
                .should().declareThrowableOfType(SQLException.class);
        rule.check(classes);
    }
}""",
    ),

    # 9 — thread, task, cache, executor, threads
    # [repo] ProxyRulesTest.no_bypass_of_proxy_logic (adapted: @Async must not be called directly)
    9: (
        "Methods annotated with @Async must not be called directly within the same class — this bypasses the proxy and the async execution.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import org.springframework.scheduling.annotation.Async;
import static com.tngtech.archunit.library.GeneralCodingRules.no_classes_should_directly_call_other_methods_declared_in_the_same_class_that_are_annotated_with;

public class AsyncProxyBypassTest {
    @Test
    public void no_bypass_of_async_proxy_logic() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = no_classes_should_directly_call_other_methods_declared_in_the_same_class_that_are_annotated_with(Async.class);
        rule.check(classes);
    }
}""",
    ),

    # 10 — event, events, activity, listeners, widget
    # [custom] No matching example in ArchUnit-Examples for event handling
    10: (
        "Event listener classes must reside in the events package and use the 'Listener' suffix.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;

public class EventListenerPackageTest {
    @Test
    public void listener_classes_should_reside_in_events_package() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = classes()
                .that().haveSimpleNameEndingWith("Listener")
                .should().resideInAPackage("..event..");
        rule.check(classes);
    }
}""",
    ),

    # 11 — test, tests, junit, mock, mocking
    # [custom] No matching example in ArchUnit-Examples for test isolation rules
    11: (
        "Production code must not import or depend on Mockito or any other test-only framework.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class TestFrameworkIsolationTest {
    @Test
    public void production_code_should_not_depend_on_mockito() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideOutsideOfPackage("..test..")
                .should().dependOnClassesThat().resideInAPackage("org.mockito..");
        rule.check(classes);
    }
}""",
    ),

    # 12 — index, replication, opensearch, codec, elasticsearch
    # [custom] No matching example in ArchUnit-Examples for search infrastructure
    12: (
        "Elasticsearch client access must be confined to the repository layer — services must not use it directly.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class SearchInfrastructureAccessTest {
    @Test
    public void only_repositories_should_use_elasticsearch_client() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideOutsideOfPackage("..repository..")
                .should().dependOnClassesThat().resideInAPackage("org.elasticsearch..");
        rule.check(classes);
    }
}""",
    ),

    # 13 — storage, store, transaction, transactions, kernel
    # [repo] DaoRulesTest.entities_must_reside_in_a_domain_package
    13: (
        "JPA entities must reside in a domain package — they must not be scattered across layers.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import javax.persistence.Entity;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;

public class EntityPackagePlacementTest {
    @Test
    public void entities_must_reside_in_a_domain_package() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = classes()
                .that().areAnnotatedWith(Entity.class)
                .should().resideInAPackage("..domain..")
                .as("Entities should reside in a package '..domain..'");
        rule.check(classes);
    }
}""",
    ),

    # 14 — logger, message, logging, log, oplog
    # [repo] CodingRulesTest.no_java_util_logging
    14: (
        "Classes must not use java.util.logging — we use SLF4J as the standard logging facade.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_JAVA_UTIL_LOGGING;

public class LoggingFrameworkTest {
    @Test
    public void classes_should_not_use_java_util_logging() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        NO_CLASSES_SHOULD_USE_JAVA_UTIL_LOGGING.check(classes);
    }
}""",
    ),

    # 15 — json, serialization, protobuf, format, serialize
    # [custom] No matching example in ArchUnit-Examples for serialization concerns
    15: (
        "DTO classes must not contain business logic and must not depend on service classes.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class DtoIsolationTest {
    @Test
    public void dto_classes_should_not_depend_on_service_layer() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().haveSimpleNameEndingWith("Dto")
                .should().dependOnClassesThat().resideInAPackage("..service..");
        rule.check(classes);
    }
}""",
    ),

    # 16 — clock, date, duration, timer, time
    # [repo] CodingRulesTest.no_jodatime
    16: (
        "Classes must not use Joda-Time. Use java.time (JSR-310) instead.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.library.GeneralCodingRules.NO_CLASSES_SHOULD_USE_JODATIME;

public class DateTimeApiTest {
    @Test
    public void classes_should_not_use_joda_time() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        NO_CLASSES_SHOULD_USE_JODATIME.check(classes);
    }
}""",
    ),

    # 17 — mvc, controller, domain, model view, key values
    # [repo] LayeredArchitectureTest.layer_dependencies_are_respected
    17: (
        "The codebase must follow a strict layered architecture: Controllers may only be accessed from outside, Services only by Controllers, Persistence only by Services.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.library.Architectures.layeredArchitecture;

public class LayeredArchitectureTest {
    @Test
    public void layer_dependencies_are_respected() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = layeredArchitecture().consideringAllDependencies()
                .layer("Controllers").definedBy("com.example.controller..")
                .layer("Services").definedBy("com.example.service..")
                .layer("Persistence").definedBy("com.example.persistence..")
                .whereLayer("Controllers").mayNotBeAccessedByAnyLayer()
                .whereLayer("Services").mayOnlyBeAccessedByLayers("Controllers")
                .whereLayer("Persistence").mayOnlyBeAccessedByLayers("Services");
        rule.check(classes);
    }
}""",
    ),

    # 18 — aws, amplify, plugin, ios, compression
    # [custom] No matching example in ArchUnit-Examples for cloud/external provider isolation
    18: (
        "AWS SDK classes must not be used directly outside of the infrastructure layer.",
        """\
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import org.junit.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

public class AwsSdkAccessTest {
    @Test
    public void aws_sdk_should_be_confined_to_infrastructure_layer() {
        JavaClasses classes = new ClassFileImporter().importPackages("com.example");
        ArchRule rule = noClasses()
                .that().resideOutsideOfPackage("..infrastructure..")
                .should().dependOnClassesThat().resideInAPackage("com.amazonaws..");
        rule.check(classes);
    }
}""",
    ),
}

_DEFAULT_TOPIC_ID = 17   # layered architecture — broad structural example
_SECOND_TOPIC_ID = 5     # DAO/service access rule — annotation/responsibility example


def get_example(topic_id: int | None) -> tuple[str, str]:
    """Return (design_rule, archunit_test) for the given BERTopic cluster ID."""
    if topic_id is None:
        return _EXAMPLES[_DEFAULT_TOPIC_ID]
    return _EXAMPLES.get(topic_id, _EXAMPLES[_DEFAULT_TOPIC_ID])


def get_examples(topic_id: int | None) -> list[tuple[str, str]]:
    """Return two complementary (design_rule, archunit_test) pairs for few-shot.

    First example: topic-specific (most relevant to the cluster).
    Second example: a general example from a different area to add variety.
    The two examples are always from different topics.
    """
    primary = get_example(topic_id)

    # Pick a secondary from a different area than the primary
    resolved_id = topic_id if (topic_id is not None and topic_id in _EXAMPLES) else _DEFAULT_TOPIC_ID
    secondary_id = _SECOND_TOPIC_ID if resolved_id != _SECOND_TOPIC_ID else _DEFAULT_TOPIC_ID
    secondary = _EXAMPLES[secondary_id]

    return [primary, secondary]
