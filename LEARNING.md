# How learning goals are taught

The study methods the goals app is built on: what works, how strong the evidence is, and how each one shows up in
plans and sessions. Use it when adding a learning goal, writing a plan, or changing how sessions run. The weekly
review and the Claude setup chat follow it too.

Researched 2026-12-20, starting from *Make It Stick* (Brown, Roediger & McDaniel, 2014) and checked against the
research since then. Sources are listed at the end.

## The short version

1. **Recall, don't reread.** Every session makes you produce answers from memory.
2. **Space it out, and come back.** Short sessions on most days. Old material keeps coming back until it sticks.
3. **Try before you're taught.** New material starts with an attempt.
4. **The tutor never does the thinking for you.** Hints before answers; answers only after you've tried.
5. **Practise in the format you'll be tested in.** Speaking, writing, interviews: practise those, not a proxy.
6. **Hard but doable.** Struggle helps only while you can still succeed.
7. **Trust mistakes, not feelings.** Weak points come from errors you actually made.

## The methods

### Retrieval practice (strong evidence)
Pulling something out of memory strengthens it far more than reading it again. This is still the best-supported
method. In real classrooms the effect is moderate rather than huge (g ≈ 0.37 across 53 studies, 2026). Recall with no
cues beats recall with cues (g ≈ 0.23), and its lead shrinks against other active methods like elaboration (g ≈ 0.14).
Practice whose format matches the real test helped more (g ≈ 0.49) than practice in a different format (g ≈ 0.29).

**In the app:**
- Sessions are made of questions you answer, not explanations you read.
- Prefer open answers: write the sentence, translate into the language, explain it in your own words, design the
  thing. Avoid multiple choice.
- Practise in the target format: for a language exam, its task types; for interviews, interview questions answered
  out loud or in writing.

### Spacing (strong evidence)
The same practice spread over days beats one long block. For language learning, a 2022 meta-analysis found spacing
helps much more on delayed tests than immediate ones (g ≈ 0.80 vs 0.58), which is the point. The best gap between
sessions isn't settled, especially for grammar.

**In the app:**
- Learning goals get short sessions on most days, not one long session a week. The weekly plan does this.
- Earlier material comes back in later sessions (see successive relearning).

### Successive relearning (strong, the most potent combination)
Retrieval and spacing together: practise an item until you get it right, then come back to it in later sessions
until you get it right again first time, several times over. In one study, 77% was still remembered three weeks
later. Most studies compare it with what students would do anyway rather than with a strict control, but it's the
best-supported way to make things last.

**In the app:**
- Every session **starts with 2–3 recall questions** on earlier material and open weak points, before anything new.
- A **weak point closes only after you get it right in 3 separate sessions.** No one decides by feel.

### Pretesting: try before you're taught (good evidence, newer)
Attempting questions on material you haven't learned yet, even getting them wrong, improves learning of it
afterwards. *Make It Stick* hinted at this. Reviews since (2023) established it for texts, videos and classrooms.

**In the app:**
- New material starts with an attempt ("What do you think goes here, and why?"). The short explanation comes after,
  then practice.

### Feedback that makes you correct yourself (good evidence for languages)
In classroom studies, pushing learners to fix their own mistake (a prompt or hint) worked better than the teacher
quietly restating the correct form (a recast). Explicit explanation of the rule helps most for complex grammar, such as
German cases.

**In the app:**
- When you're wrong, the tutor points at the problem or the rule and lets you try again. It gives the answer only on
  the second miss, with the rule behind it.

### Interleaving: mix only what's confusable (moderate evidence, with limits)
Mixing problem types helps when they're easy to confuse, because you learn to tell them apart (g ≈ 0.42 overall,
2019). It doesn't help, and can hurt, for word lists and reading-heavy material. This is the biggest refinement to
*Make It Stick*.

**In the app:**
- Mix confusable things within a session: the cases (der/den/dem), Akkusativ vs Dativ prepositions, similar attack
  types, similar architecture patterns.
- Don't interleave vocabulary. Flashcards (Anki) handle vocabulary.

### Desirable difficulty, but doable (strong, with a caveat)
Effortful practice makes learning last, but only while it's achievable. Too hard stops helping. People also avoid
effortful methods when studying alone, because they feel worse and pay off later (2023 review). So the effort should
be built into the sessions, not left to willpower.

**In the app:**
- The tutor adjusts: if you're missing most answers, it steps down (smaller steps, a worked example); if it's easy,
  it steps up.
- Expect sessions to feel harder than rereading. That's the method working.

### Worked examples for new material (good evidence, for beginners)
When something is entirely new, studying a worked example first, then solving similar problems with less and less
help, beats solving from scratch. The benefit fades as you get better, and then problem-solving wins.

**In the app:**
- Early in a topic: an example, then a similar problem to solve. Later in a topic: straight to problems.

### Self-explanation and elaboration (moderate evidence)
Explaining why something is so, and connecting it to what you know, helps understanding. It's weaker than retrieval
on its own, so use it alongside retrieval, not instead.

**In the app:**
- "Why is it *dem* here?" and "Why would an architect pick this over that?" are good follow-ups after an answer.

### Calibration: feelings aren't evidence (strong)
How well you feel you know something is a poor guide to how well you do. Fluency from rereading feels like learning.

**In the app:**
- Weak points come only from actual mistakes in sessions.
- The recap at the end says what you got right and wrong, not how it felt.

## AI tutors: guardrails matter

- **Without guardrails, an AI makes you worse.** High-school students who practised maths with plain ChatGPT scored
  17% lower on exams once it was taken away. They had used it as a crutch (PNAS, 2025). A version with tutoring
  guardrails removed the harm.
- **With the right design, it works very well.** A Harvard physics tutor that gave one step at a time and never the
  full solution produced more than double the learning gains of an in-class active-learning lesson (Scientific
  Reports, 2025).

**The tutor's rules:**
- Never answer a question you haven't attempted. One step at a time.
- Hints before answers; the answer only after a second miss.
- Keep turns short. You do most of the work.
- Don't accept "I get it". Check with a question.

## What not to do

- **Rereading, highlighting and summarising** feel productive but rank low for lasting learning (Dunlosky et al.,
  2013).
- **Recognition instead of recall:** multiple choice and "does this look right?" are weaker than producing the answer.
- **Learning styles:** there's no good evidence that matching teaching to a "visual" or "auditory" style helps.
- **Cramming:** a block the night before works for the next day and fades fast.

## Notes per kind of goal

**A language** (e.g. German)
- Vocabulary goes in Anki with the **FSRS** scheduler on (Anki 23.10+; fewer reviews for the same retention).
- Sessions cover grammar and production: writing, translating into the language, gap-fills with a reason. Mix
  confusable grammar.
- Corrections are prompts first, then the rule.
- Listening and reading (shows, podcasts, graded readers) count as practice. They're logged as minutes, outside the
  tutor.
- Explanations in English unless the plan says otherwise; exercises in the language.

**A technical or career goal** (e.g. security architect)
- Concepts are retrieved and explained in your own words, not reread.
- Practise in the target format: design questions, scenario questions, threat models, mock interview answers.
- New topics start with a worked example, then problems with less and less help.
- Mix similar concepts (attack types, controls, architecture patterns) so you learn to tell them apart.

## Checklist for a new learning goal

When setting up a goal (Claude's setup chat, or by hand), the plan should say:
1. **The aim and the deadline,** and **how you'll be tested** (an exam, interviews, a real-world task). Sessions
   practise in that format.
2. **Where you are now,** so difficulty starts right.
3. **Stages,** each with what it covers and how you'll know it's done (a check you pass, not a feeling).
4. **What lives outside the tutor** (Anki, shows, reading, labs), logged as minutes.
5. **Which things are confusable** and should be mixed.
6. **Language and level** for explanations.
7. **Time per week,** as short sessions on most days.

## Sources

- Brown, Roediger & McDaniel (2014). *Make It Stick: The Science of Successful Learning.* Harvard University Press.
- [Retrieval, spacing and interleaving in real classrooms: meta-analysis (2026)](https://link.springer.com/article/10.1007/s10648-026-10225-5)
- [Retrieval practice vs elaborative encoding: meta-analysis (2025)](https://link.springer.com/article/10.1007/s10648-025-10076-6)
- [Spacing and retrieval practice in maths: meta-analysis (2025)](https://link.springer.com/article/10.1007/s10648-025-10035-1)
- [Successive relearning: Dunlosky, Greve, Badali, Wissman & Rawson (2022)](https://journals.sagepub.com/doi/full/10.1177/09637214221100484)
- [Interleaving meta-analysis: Brunmair & Richter (2019)](https://pubmed.ncbi.nlm.nih.gov/31556629/)
- [Students and effortful methods, "Worth the Effort" (2023)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10858853/)
- [Pretesting: Pan & Carpenter (2023)](https://link.springer.com/10.1007/s10648-023-09814-5)
- [Corrective feedback in second-language classrooms: Lyster & Saito (2010)](https://escholarship.mcgill.ca/downloads/6w924g64b)
- [Spaced practice in second-language learning: Kim & Webb (2022), as summarised in SSLLT](https://pressto.amu.edu.pl/index.php/ssllt/article/download/49487/43675/136838)
- [Generative AI without guardrails can harm learning (PNAS 2025)](https://knowledge.wharton.upenn.edu/article/without-guardrails-generative-ai-can-harm-education)
- [AI tutoring outperforms in-class active learning (Scientific Reports 2025)](https://pmc.ncbi.nlm.nih.gov/articles/PMC12179260/)
- Dunlosky, Rawson, Marsh, Nathan & Willingham (2013). Improving students' learning with effective learning
  techniques. *Psychological Science in the Public Interest*, 14(1).
- Pashler, McDaniel, Rohrer & Bjork (2008). Learning styles: concepts and evidence. *Psychological Science in the
  Public Interest*, 9(3).
- [Anki's FSRS scheduler](https://docs.ankiweb.net/faqs/what-spaced-repetition-algorithm)
