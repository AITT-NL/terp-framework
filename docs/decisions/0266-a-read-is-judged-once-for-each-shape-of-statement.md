# 0266 — A read is judged once for each shape of statement

- **Status:** Proposed on 2026-12-24. Accepted when it is merged. Held by
  `tests/architecture/test_core_table_reads.py`.
- **Date:** 2026-12-24.
- **Amends:** [ADR 0204](0204-a-statistic-is-declared-on-the-service-like-a-filter.md), decision 6:
  every SELECT is still judged by the same rules, and refused with the same words, but what
  follows from its shape alone is worked out once. What decision 6 says about the context stays:
  whether a table carries row scope is asked at every read.

## Context

Before a read runs, the request session looks whether it reaches a row-scoped table past the
entities it names, and refuses it if so (ADR 0204, decision 6). To know which tables a SELECT
reads it asks SQLAlchemy's `get_final_froms()`. That method compiles the whole statement, and
nothing of it is kept. SQLAlchemy's own documentation says it is "not well performing for an ORM
enabled statement". So every read was compiled again, although SQLAlchemy itself compiles each
shape of statement once and remembers it.

Measured with the example app on PostgreSQL, before and after by turns, on a busy machine:

| Processor time of the API process, median of 9 rounds of 100 requests | before | after |
|---|---|---|
| a list of 50 rows | 9.9 ms | 7.3 ms |
| one row | 6.0 ms | 4.5 ms |
| a create | 7.0 ms | 5.7 ms |
| a change | 9.7 ms | 6.4 ms |

An earlier series gave 31, 35, 20 and 18% less. The check itself took 0.3 ms for a row or a page
and 0.6 ms for the count of that page. It now takes 0.01 ms.

An earlier build of this module kept a judgement that depended on who was asking. The first read
of an owner's table through Core had no actor, so it passed, and later ones passed with it. ADR
0204 records that under *What the review changed*. A memory here has to be one that cannot repeat
it.

## Decision

1. **What is remembered.** Per shape: the refusals its text gives (literal SQL, a FROM element the
   session does not know), and the tables it reads past its entities, each with its models and the
   place where it stands. That follows from the statement and the mapped classes only.
2. **What is never remembered.** Whether one of those tables carries row scope. The session asks
   that at every read, in the read's own context, as before. The memory holds models and never a
   verdict, so a read without an actor cannot decide for the next one.
3. **The shape is SQLAlchemy's cache key.** By that key SQLAlchemy sends SQL that it compiled for
   an earlier statement. Two statements with one key are sent as the same SQL, so they read the
   same tables. The row scope the session attached just before is part of the statement, and so of
   the key. Values are not in it: two pages, or two lists of values, share one shape. SQLAlchemy
   needs the key a moment later anyway and keeps it on the statement.
4. **What a model writes into a read stands beside the key.** The key names a model, and a model
   can be given a property after its first read. So the shape also holds the SQL of the column
   properties of every model the read reaches, and those models' relationships: a relationship
   that is loaded with a join brings its own tables, such as the link table of a many-to-many.
   SQLAlchemy makes a model's collection of relationships anew when the model, or a subclass of
   it, gets another property.
5. **Where the key can leave something out, the statement is judged at every read.** This holds
   for a statement, or a column property, that contains:
   - an SQL element, a function or an option of a class that is not SQLAlchemy's or SQLModel's.
     Such a class says itself whether its key is complete;
   - a lambda, which can leave out what it takes from around it;
   - an option without a key, or an option anywhere but on the statement itself. SQLAlchemy leaves
     an option without a key out of the statement's key, and one in a subquery would go unnoticed.

   The same holds for a statement that has no key, such as one with a `VALUES` list.
6. **What ends the memory.** A new mapped class: the session starts an empty memory, and an answer
   that is being worked out at that moment lands in the old one, which nobody reads any more. The
   lookup from tables to models stands in the same memory and follows the same rule. And the
   limit: at 500 shapes, as many as SQLAlchemy keeps, all are forgotten and each is judged again
   at its next read. A shape is stored in one step, when its judgement is complete, so another
   thread finds the whole answer or none.

## Consequences

- The same reads pass and the same reads are refused, with the same text. An app changes nothing.
- The first read of each shape costs somewhat more than it did, because its key is checked as well.
- An app that defines SQL elements or functions of its own gains nothing for the reads that hold
  one. Their check costs about a tenth more, 0.04 ms.
- The memory is one for the process and is lost with it. It has no setting.
- `_generate_cache_key` has an underscore, but SQLAlchemy's own documentation of caching for custom
  elements uses it. If a later version changes what it returns, the tests of the shapes fail.

## Alternatives considered

- **The same SQLAlchemy code with an empty compiler.** It gives the same list without the text, but
  it saves only a part of the time and rests on two private methods.
- **A quick way out for simple statements**, where every element names a mapped entity. It is a
  second set of reasons that must stay equal to the first for ever.
- **The FROM list of the statement SQLAlchemy has compiled.** The refusal has to come before the
  read, and the compiled form is made after it.
- **Remembering the entities a statement names as well.** An alias belongs to its own statement:
  another one with the same key has another alias, and the criteria must go to its own.
- **Trusting the key of every class.** An app's class can say its key is complete and be wrong.
  SQLAlchemy would then send the wrong SQL now and then, but a guard must not depend on it.
