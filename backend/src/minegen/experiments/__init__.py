"""Experiments (Phase 24, rule 237): several cases on ONE fixed input set,
kept so that they can be opened and computed again another day.

What this package owns — and it is all it owns:

* ``definitions``: what an experiment asks. A request (an explicit list of
  cases, or axes whose product is the list) is checked and normalized into an
  ordered list of cases, each with a stable ``caseId`` and exactly one of them
  the baseline;
* ``design`` (Phase 24C, rule 238): the SECOND kind of experiment — two
  candidates of one layout catalogue, each designed again from kept design
  inputs. Its request, its definition, the identity of a candidate case (the
  kept inputs, the catalogue and the candidate — never a rank or a position)
  and the stages a candidate goes through. A what-if is untouched by it;
* ``records``: what is kept — the record of a captured input set, of an
  experiment, of a run, of a case result and of a finished run — and what a
  request for them answers;
* ``runner``: what a run does and in which order: its state
  (QUEUED → RUNNING → SUCCEEDED / PARTIAL / FAILED / CANCELLED), one case
  after another through the public evaluation entry, a result published
  before it is counted, the final record last, a cancellation and the final
  record in ONE order;
* ``integrity``: which records belong TOGETHER — an experiment and the
  capture it names, a stored definition and what it was normalized to, a run
  and the definition it was registered with, a result and its case, a record
  and the evaluation contract this build evaluates. Pure: records in, what is
  wrong out;
* ``export``: a run that has ended as ONE document, and that document as
  rows — from the stored records, nothing evaluated and nothing re-derived;
* ``objectives`` (Phase 24E, rule 239): two objectives over ONE ended run —
  which of its cases can be compared, which are outside a condition a reader
  set and which are not dominated. From the stored numbers as they are: no
  weight, no score, no rank, no recommendation;
* ``ports``: what it needs from outside to do that — somewhere to keep
  records (``RunStore``) and, for a design run, somebody who designs a
  candidate again (``CandidateWorkshop``) — as interfaces. It implements
  none of them.

What it never does: it opens no file and knows no directory, reaches no
service and no store, sends no request, and calculates nothing of a mine —
every number of a case comes from ``minegen.analysis.evaluation`` (BE-05: the
names in that module's ``__all__`` and nothing else of the engines), and the
only arithmetic here is the plain difference of two such numbers (and
``objectives`` only COMPARES them: nothing is added, scaled or rounded).

The service layer captures the inputs, keeps and restores them, and hands
this package a snapshot — or a workshop — and a store
(``services/experiment_service.py``, ``services/experiment_store.py``,
``services/experiment_design.py``).
"""
