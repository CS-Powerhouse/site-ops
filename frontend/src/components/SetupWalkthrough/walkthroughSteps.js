// The walkthrough's steps and how a person moves through them. Plain data and one reducer, so the order,
// what can be skipped and what each step remembers are tested without a screen.

export const STEPS = [
    { id: "welcome", title: "What Site Ops does", optional: false },
    { id: "first-site", title: "Add your first site", optional: false },
    { id: "first-check", title: "Run its first check", optional: false },
    {
        id: "server-login",
        title: "Server login",
        optional: true,
        adds: "Checks that read the server itself: the files a deploy put there and the server's logs.",
    },
    {
        id: "alert-email",
        title: "Alert email",
        optional: true,
        adds: "An email when a site goes down or recovers, so you hear about a fault from Site Ops.",
    },
    { id: "done", title: "You are set", optional: false },
];

export const INITIAL_STATE = Object.freeze({ index: 0, outcomes: {}, siteName: null });

const lastIndex = STEPS.length - 1;

/**
 * `next` finishes the current step and moves on; `skip` is `next` for an optional step and says so;
 * `back` returns without erasing what was done; `siteAdded` remembers which site the later steps are about;
 * `restart` begins again, keeping the site (Help reopens the walkthrough).
 */
export function walkthroughReducer(state, action) {
    const step = STEPS[state.index];
    switch (action.type) {
        case "next":
            return { ...state, index: Math.min(state.index + 1, lastIndex), outcomes: { ...state.outcomes, [step.id]: "done" } };
        case "skip":
            if (!step.optional) return state;
            return { ...state, index: Math.min(state.index + 1, lastIndex), outcomes: { ...state.outcomes, [step.id]: "skipped" } };
        case "back":
            return { ...state, index: Math.max(state.index - 1, 0) };
        case "siteAdded":
            return { ...state, siteName: action.siteName };
        case "restart":
            return { ...INITIAL_STATE, siteName: state.siteName };
        default:
            return state;
    }
}

/** Where each step stands for the progress list: done, skipped, current or still to come. */
export function stepStatus(state, index) {
    if (index === state.index) return "current";
    const outcome = state.outcomes[STEPS[index].id];
    if (outcome) return outcome;
    return index < state.index ? "done" : "upcoming";
}
