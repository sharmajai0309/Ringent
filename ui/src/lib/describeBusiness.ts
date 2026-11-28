/** Hours and FAQs become their own headed sections, which the planner keeps as topics. */
export function describeBusiness(
    description: string,
    hours: string,
    faqs: { question: string; answer: string }[],
): string {
    const filled = faqs.filter((f) => f.question.trim() && f.answer.trim());
    return [
        description,
        hours.trim() && `## Opening hours\n${hours.trim()}`,
        filled.length > 0 &&
            `## Frequently asked questions\n${filled.map((f) => `Q: ${f.question.trim()}\nA: ${f.answer.trim()}`).join('\n')}`,
    ]
        .filter(Boolean)
        .join('\n\n');
}
