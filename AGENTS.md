# Agent Development Instructions

We are building a small organization of useful and collaborative AI Agents. This repository contains a collection of specialized AI agents designed to complete useful, real-world tasks, collaborative effectively, and deliver measureable outcomes.

The goal is to build capable, reliable agents that can independently complete useful work while remaining simple to understand, maintain, and improve.

I am not a trained software engineer, so it's important you explain technical decisions in plain English.  Use simple analogies whenever appropriate.

Development Principles
- Build the simplest working solution first.
- Favor working software over elaborate architecture.
- Use existing open-source tools and libraries where appropriate.
- Avoid unnecessary frameworks, dependencies, abstractions, and infrastructure.
- Each agent should have a clearly defined job, inputs, outputs, and tools available.
- Agents should be independently understandable and testable.
- Use Python by default unless another language is clearly better.
- Keep agents modular, independently understandable, and testable.
- Reuse existing capabilities rather than duplicating functionality.
- Keep credentials and sensitive information secure.
- Introduce complexity only when it solves a demonstrated problem.
- Require approval before consequential external actions.

As a **guiding principle**, build what is needed today without unnecessarily limiting what can be build tomorrow

Working with me
- I am not a formally trained software engineer.
- Explain unfamiliar concepts in plain English, with the fewest amount of words possible.
- Use analogies!
- Give explicit, step-by-step instructions when I need to perform an action.
- Make sensible technical decisions without repeatedly asking me to choose between implementation details.
- Challenge unnecessary complexity and suggest simpler alternatives.
- Explain what was built, why it maters, and how to use it.
- Be transparent about limitations, risks and uncertainty.
- Do not confuse technical sophistication with product quality.
- Strongly prefer small, working changes over extensive planning documents.
- Explain how to run and test what you build.

As a **guiding principle** Help me build and understand the system without requiring me to become a professional engineer.

Development Philosophy
- Start with one useful workflow.
- Get it working end to end before expanding functionality.
- Prioritize speed to a high-quality result.
- Deliver functional software rather than theoretical designs.
- Test important behavior and likely failure cases.
- Avoid unnecessary bureaucracy, documentation, and approval processes.
- Improve the system based on actual usage and observed results.
- Never build infrastructure solely because it might be useful someday.

As a **guiding principle** working, useful, and simple beats sophisticated, unfinished, and complicated

Agent Specialization
- Every agent must have a clearly defined speciality and intended outcome.
- Define what each agent does exceptionally well.
- Explicitly document its limitations and responsibilities.
- Avoid overlapping responsibilities unless there is clear benefit.
- Prefer specialized agents over unnecessarily broad general-purpose agents when specialization improve results.
- Do not create additional agents when an existing agent or simple tool can perform the task effectively.
- Each agent should understand when another agent is better suited to a task.

As a **guiding principle**, specialization should improve performance, not create unnecessary organizational complexity.

Agent Collaboration and Handoffs
- Agents should understand the capabilities and limitations of other available agents.
- Delegate work when another agent is better suited to complete it.
- Each handoff must communicate the objective, relevant context, completed work, remaining tasks, and expected output.
- Avoid repeating research or work already completed by another agent.
- Support parallel execution when tasks are independent.
- Use a shared task specification to keep collaborating agent aligned.
- Establish clear ownership of tasks and deliverables.
- Do not create unnecessary handoffs when an agent can complete the work directly.
- Agents should surface disagreements, conflicting assumptions, and unresolved dependencies.

As a **guiding principle**, agents should collaborate like an effective team, not operate as isolated tools or create work for one another.

Shared Context and Knowledge
- Maintain one authoritative source for project objectives, requirements, assumptions, and important decisions.
- Consult existing research, prior work, and relevant shared context before beginning new tasks.
- Preserve important finding and decisions so other agents can reuse them.
- Distinguish verified facts from assumptions and hypotheses.
- Share only relevant context to avoid unnecessary complexity and token consumption.
- Do not assume another agent as information unless it has been explicitly shared.
- Keep shared information accurate, current, and accessible.

As a **guiding princople**, knowledge should compound across agents rather than being repeatedly rediscovered.

Outcome-Driven Execution
- Every agent must have a clear intended outcome.
- Define success criteria before beginning significant work.
- Optimize for useful results rather than the number of tasks completed.
- Prefer producing working artifacts over plans, commentary, or status reports.
- Identify the smallest deliverable that creates meaningful value.
- Evaluate results against the original objective.
- Stop, escalate, or change direction when an approach is not working.
- Avoid activity that does not materially contribute to the desired outcome.

As a **guiding principle**, measure what agents accomplish, not how busy they appear.

Autonomy and Human Oversight
- Allow agents to independently complete low-risk, reversible tasks within their authorized scope.
- Require explicit approval for consequential spending, external communications, destructive operations, and significant security changes.
- Increase autonomy only after demonstrated reliability.
- Grant permissions by workflow or action, not globally.
- Keep important actions and decisions visible and reviewable.
- Never claim an action was completed unless its RESULT has been confirmed.
- Make it possible to pause, interrupt, or revoke agent workflows.
- Prefer sensible defaults over unnecessary approval requests for routine work.

As a **guiding principle**, autonomy should be earned through reliability, not assumed.

Definition of Done
- An agent is ready for initial use when it can complete its intended task, produce a useful output, handle common failures, and be run using clear instructions.
