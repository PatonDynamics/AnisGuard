// Opt-in bundle proposal mechanics. Source identity and emitted evidence are
// checked by the caller; a numeric optimum is never a factual-truth claim.
#ifndef ANISGUARD_EXPERIMENTAL_CONTROLLER_DYNAMICS_HPP
#define ANISGUARD_EXPERIMENTAL_CONTROLLER_DYNAMICS_HPP

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <limits>
#include <numeric>
#include <string>
#include <utility>
#include <vector>

namespace anisguard_dynamics {

struct Interaction {
    std::size_t i = 0, j = 0;
    double weight = 0;
};
struct ConditionalCoverage {
    std::size_t gate = 0;
    std::vector<std::size_t> evidence;
    double weight = 0;
};

struct Problem {
    std::vector<double> utilities, costs, requirement_weights;
    std::vector<std::vector<double>> coverage;
    // child -> required parent. Cycles denote a jointly selected group.
    std::vector<std::pair<std::size_t, std::size_t>> dependencies, hard_conflicts;
    std::vector<Interaction> conflicts, redundancy, rewards;
    std::vector<ConditionalCoverage> conditional_coverage;
    std::size_t max_items = 6;
    double max_cost = 4096, cost_weight = .2, confinement = .02;
};

struct Options {
    std::string solver = "discrete";
    std::size_t steps = 128, sample_interval = 4;
    double step_size = .08, damping = .15, deadline_ms = 100;
};

struct Result {
    bool ok = false;
    std::string status, reason, solver;
    std::vector<std::size_t> selected, baseline_selected, unmet_requirements;
    double objective = 0, baseline_objective = 0;
    double selected_cost = 0, baseline_cost = 0;
    double initial_energy = 0, final_energy = 0, max_energy_error = 0, elapsed_ms = 0;
    std::size_t steps_requested = 0, steps_completed = 0;
    std::size_t proposals_evaluated = 0, numerical_failures = 0;
    bool baseline_complete = true, time_budget_exhausted = false;
    bool steps_exhausted = false, improved_over_baseline = false;
    std::vector<double> final_q, final_p;
};

struct State { std::vector<double> q, p; };
struct Evaluation {
    bool ok = false;
    std::string reason;
    double potential = 0;
    std::vector<double> gradient;
};

inline bool bounded(double x, double lo, double hi) {
    return std::isfinite(x) && x >= lo && x <= hi;
}

inline std::string validate(const Problem& a) {
    const auto n = a.utilities.size(), m = a.requirement_weights.size();
    if (n > 64 || m > 32) return "dimension exceeds 64 candidates or 32 requirements";
    if (a.costs.size() != n || a.coverage.size() != n)
        return "utilities, costs and coverage dimensions disagree";
    if (a.max_items > 64 || !bounded(a.max_cost, 1e-12, 1e9) ||
        !bounded(a.cost_weight, 0, 1e6) || !bounded(a.confinement, 0, 1e6))
        return "invalid item, cost or confinement bound";
    for (std::size_t i = 0; i < n; ++i) {
        if (!bounded(a.utilities[i], -1e6, 1e6) || !bounded(a.costs[i], 0, 1e9))
            return "nonfinite or out-of-range utility/cost";
        if (a.coverage[i].size() != m) return "coverage row width disagrees";
        for (double v : a.coverage[i])
            if (!bounded(v, 0, 1)) return "coverage must be finite in [0,1]";
    }
    for (double w : a.requirement_weights)
        if (!bounded(w, 0, 1e6)) return "invalid requirement weight";
    for (const auto* edges : {&a.dependencies, &a.hard_conflicts}) {
        if (edges->size() > 4096) return "too many hard edges";
        for (auto edge : *edges)
            if (edge.first >= n || edge.second >= n || edge.first == edge.second)
                return "invalid hard edge endpoint";
    }
    for (const auto* edges : {&a.conflicts, &a.redundancy, &a.rewards}) {
        if (edges->size() > 4096) return "too many penalty edges";
        for (auto edge : *edges)
            if (edge.i >= n || edge.j >= n || edge.i == edge.j ||
                !bounded(edge.weight, 0, 1e6)) return "invalid penalty edge";
    }
    if (a.conditional_coverage.size() > 128) return "too many conditional coverage terms";
    for (const auto& term : a.conditional_coverage) {
        if (term.gate >= n || term.evidence.size() > 64 || !bounded(term.weight, 0, 1e6))
            return "invalid conditional coverage term";
        std::vector<unsigned char> seen(n, 0);
        for (auto i : term.evidence)
            if (i >= n || i == term.gate || seen[i]++) return "invalid conditional evidence endpoint";
    }
    return {};
}

inline std::string validate(const Options& o) {
    if (o.solver != "discrete" && o.solver != "hamiltonian" &&
        o.solver != "port_hamiltonian") return "unknown solver";
    if (o.steps > 4096 || o.sample_interval < 1 || o.sample_interval > 4096 ||
        !bounded(o.step_size, 1e-8, 1) || !bounded(o.damping, 0, 100) ||
        !bounded(o.deadline_ms, 0, 2000)) return "invalid solver budget or integrator option";
    return {};
}

inline std::vector<unsigned char> bits(const Problem& a,
                                     const std::vector<std::size_t>& selected) {
    std::vector<unsigned char> x(a.utilities.size(), 0);
    for (auto i : selected) if (i < x.size()) x[i] = 1;
    return x;
}

inline double cost(const Problem& a, const std::vector<std::size_t>& selected) {
    double total = 0;
    for (auto i : selected) {
        if (i >= a.costs.size()) return std::numeric_limits<double>::infinity();
        total += a.costs[i];
    }
    return total;
}

inline bool feasible(const Problem& a, const std::vector<std::size_t>& selected) {
    if (!validate(a).empty()) return false;
    if (selected.size() > a.max_items) return false;
    auto x = bits(a, selected);
    std::size_t unique = std::accumulate(x.begin(), x.end(), std::size_t(0));
    if (unique != selected.size() || cost(a, selected) > a.max_cost) return false;
    for (auto edge : a.dependencies)
        if (x[edge.first] && !x[edge.second]) return false;
    for (auto edge : a.hard_conflicts)
        if (x[edge.first] && x[edge.second]) return false;
    return true;
}

// This multilinear relaxation agrees with the discrete objective at binary x.
// It is a utility of supplied evidence features, not probability or truth.
inline double discrete_objective(const Problem& a,
                                 const std::vector<std::size_t>& selected) {
    if (!feasible(a, selected)) return -std::numeric_limits<double>::infinity();
    const auto x = bits(a, selected);
    double value = 0;
    for (auto i : selected)
        value += a.utilities[i] - a.cost_weight * a.costs[i] / a.max_cost;
    for (std::size_t r = 0; r < a.requirement_weights.size(); ++r) {
        double missing = 1;
        for (auto i : selected) missing *= 1 - a.coverage[i][r];
        value += a.requirement_weights[r] * (1 - missing);
    }
    for (const auto* edges : {&a.conflicts, &a.redundancy})
        for (auto edge : *edges)
            if (x[edge.i] && x[edge.j]) value -= edge.weight;
    for (const auto& edge : a.rewards)
        if (x[edge.i] && x[edge.j]) value += edge.weight;
    for (const auto& term : a.conditional_coverage) if (x[term.gate])
        for (auto i : term.evidence) if (x[i]) { value += term.weight; break; }
    return value;
}

inline double sigmoid(double q) {
    // Avoid exp overflow at either sign, without clipping or changing the ODE.
    if (q >= 0) return 1 / (1 + std::exp(-q));
    const double e = std::exp(q);
    return e / (1 + e);
}

inline Evaluation evaluate_continuous(const Problem& a, const std::vector<double>& q) {
    Evaluation out;
    const auto n = a.utilities.size(), m = a.requirement_weights.size();
    if (!(out.reason = validate(a)).empty()) return out;
    if (q.size() != n) { out.reason = "state dimension disagrees"; return out; }
    std::vector<double> x(n), dF(n), prefix(n + 1), suffix(n + 1);
    out.gradient.resize(n);
    double F = 0;
    for (std::size_t i = 0; i < n; ++i) {
        if (!bounded(q[i], -1e6, 1e6)) {
            out.reason = "nonfinite or unbounded coordinate"; return out;
        }
        x[i] = sigmoid(q[i]);
        dF[i] = a.utilities[i] - a.cost_weight * a.costs[i] / a.max_cost;
        F += dF[i] * x[i];
        out.potential += .5 * a.confinement * q[i] * q[i];
    }
    for (std::size_t r = 0; r < m; ++r) {
        prefix[0] = suffix[n] = 1;
        for (std::size_t i = 0; i < n; ++i)
            prefix[i + 1] = prefix[i] * (1 - a.coverage[i][r] * x[i]);
        for (std::size_t i = n; i > 0; --i)
            suffix[i - 1] = suffix[i] * (1 - a.coverage[i - 1][r] * x[i - 1]);
        F += a.requirement_weights[r] * (1 - prefix[n]);
        // Products excluding i avoid division by a possibly vanishing factor.
        for (std::size_t i = 0; i < n; ++i)
            dF[i] += a.requirement_weights[r] * a.coverage[i][r] *
                     prefix[i] * suffix[i + 1];
    }
    for (const auto* edges : {&a.conflicts, &a.redundancy}) {
        for (auto edge : *edges) {
            F -= edge.weight * x[edge.i] * x[edge.j];
            dF[edge.i] -= edge.weight * x[edge.j];
            dF[edge.j] -= edge.weight * x[edge.i];
        }
    }
    for (const auto& edge : a.rewards) {
        F += edge.weight * x[edge.i] * x[edge.j];
        dF[edge.i] += edge.weight * x[edge.j];
        dF[edge.j] += edge.weight * x[edge.i];
    }
    for (const auto& term : a.conditional_coverage) {
        double missing = 1;
        for (auto i : term.evidence) missing *= 1 - x[i];
        F += term.weight * x[term.gate] * (1 - missing);
        dF[term.gate] += term.weight * (1 - missing);
        for (auto i : term.evidence) {
            double except = 1;
            for (auto k : term.evidence) if (k != i) except *= 1 - x[k];
            dF[i] += term.weight * x[term.gate] * except;
        }
    }
    out.potential -= F;
    for (std::size_t i = 0; i < n; ++i) {
        out.gradient[i] = a.confinement * q[i] - dF[i] * x[i] * (1 - x[i]);
        if (!std::isfinite(out.gradient[i])) {
            out.reason = "nonfinite gradient"; return out;
        }
    }
    out.ok = std::isfinite(out.potential);
    if (!out.ok) out.reason = "nonfinite potential";
    return out;
}

inline bool energy(const Problem& a, const State& state, double& H,
                   std::string* reason = nullptr) {
    auto v = evaluate_continuous(a, state.q);
    if (!v.ok || state.p.size() != state.q.size()) {
        if (reason) *reason = v.ok ? "momentum dimension disagrees" : v.reason;
        return false;
    }
    H = v.potential;
    for (double p : state.p) {
        if (!bounded(p, -1e6, 1e6)) {
            if (reason) *reason = "nonfinite or unbounded momentum";
            return false;
        }
        H += .5 * p * p;
    }
    if (!std::isfinite(H)) {
        if (reason) *reason = "nonfinite energy";
        return false;
    }
    return true;
}

// gamma=0: velocity Verlet (kick/drift/kick), a symplectic reversible map.
// gamma>0: exact half friction -> Verlet -> exact half friction (Strang split).
// The damped continuous ODE has dH/dt=-gamma*||p||^2. Discrete monotonicity is
// deliberately NOT promised. Failure leaves the caller's last state intact.
inline bool integrate_step(const Problem& a, State& state, double h, double gamma = 0,
                           std::string* reason = nullptr) {
    if (!std::isfinite(h) || std::abs(h) > 1 || std::abs(h) < 1e-8 ||
        !bounded(gamma, 0, 100)) {
        if (reason) *reason = "invalid integration step or damping";
        return false;
    }
    double unused;
    if (!energy(a, state, unused, reason)) return false;
    State next = state;
    auto first = evaluate_continuous(a, next.q);
    const double decay = std::exp(-gamma * h / 2);
    for (std::size_t i = 0; i < next.q.size(); ++i) {
        next.p[i] = decay * next.p[i] - .5 * h * first.gradient[i];
        next.q[i] += h * next.p[i];
    }
    auto second = evaluate_continuous(a, next.q);
    if (!second.ok) { if (reason) *reason = second.reason; return false; }
    for (std::size_t i = 0; i < next.q.size(); ++i)
        next.p[i] = (next.p[i] - .5 * h * second.gradient[i]) * decay;
    if (!energy(a, next, unused, reason)) return false;
    state = std::move(next);
    return true;
}

// Finite closure rather than recursive traversal: cyclic dependencies remain a
// single atomic selection, and infeasible groups are refused without truncation.
inline bool deadline_reached(const std::chrono::steady_clock::time_point* deadline) {
    return deadline && std::chrono::steady_clock::now() >= *deadline;
}

inline std::vector<std::size_t> add_closure(const Problem& a,
                                          const std::vector<std::size_t>& selected,
                                          std::size_t seed,
                                          const std::chrono::steady_clock::time_point* deadline = nullptr) {
    if (deadline_reached(deadline)) return {};
    if (!validate(a).empty()) return {};
    auto x = bits(a, selected);
    if (seed >= x.size()) return {};
    x[seed] = 1;
    for (std::size_t pass = 0; pass < x.size(); ++pass) {
        if (deadline_reached(deadline)) return {};
        bool changed = false;
        for (auto edge : a.dependencies) {
            if (x[edge.first] && !x[edge.second]) {
                x[edge.second] = 1; changed = true;
            }
        }
        if (!changed) break;
    }
    std::vector<std::size_t> out;
    for (std::size_t i = 0; i < x.size(); ++i) if (x[i]) out.push_back(i);
    return feasible(a, out) ? out : std::vector<std::size_t>{};
}

inline std::vector<std::size_t> project(
    const Problem& a, const std::vector<double>& q,
    const std::chrono::steady_clock::time_point* deadline = nullptr) {
    if (q.size() != a.utilities.size()) return {};
    for (double v : q) if (!bounded(v, -1e6, 1e6)) return {};
    std::vector<std::size_t> order(q.size());
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&](std::size_t i, std::size_t j) {
        return q[i] > q[j];
    });
    std::vector<std::size_t> selected;
    for (auto i : order) {
        if (deadline_reached(deadline)) break;
        if (q[i] <= 0) break;
        auto attempt = add_closure(a, selected, i, deadline);
        if (!attempt.empty()) selected = std::move(attempt);
    }
    return selected;
}

inline Result solve(const Problem& a, const Options& o = {}) {
    const auto start = std::chrono::steady_clock::now();
    Result out;
    out.solver = o.solver; out.steps_requested = o.steps;
    auto finish = [&]() {
        out.elapsed_ms = std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - start).count();
        return out;
    };
    out.reason = validate(a);
    if (!out.reason.empty()) { out.status = "invalid_problem"; return finish(); }
    out.reason = validate(o);
    if (!out.reason.empty()) { out.status = "invalid_options"; return finish(); }
    const auto deadline = start + std::chrono::duration_cast<std::chrono::steady_clock::duration>(
        std::chrono::duration<double, std::milli>(o.deadline_ms));
    auto expired = [&]() {
        return std::chrono::duration<double, std::milli>(
            std::chrono::steady_clock::now() - start).count() >= o.deadline_ms;
    };
    out.ok = true;
    out.status = "completed";
    // Common deterministic baseline for all three arms: best positive marginal
    // feasible dependency closure, stopping when no addition improves utility.
    while (out.baseline_selected.size() < a.max_items) {
        std::vector<std::size_t> best;
        double best_value = out.baseline_objective;
        for (std::size_t i = 0; i < a.utilities.size(); ++i) {
            if (expired()) { out.time_budget_exhausted = true; break; }
            auto attempt = add_closure(a, out.baseline_selected, i, &deadline);
            if (expired()) { out.time_budget_exhausted = true; break; }
            if (attempt.empty() || attempt == out.baseline_selected) continue;
            double value = discrete_objective(a, attempt);
            if (value > best_value + 1e-12) {
                best_value = value; best = std::move(attempt);
            }
        }
        if (out.time_budget_exhausted) { out.baseline_complete = false; break; }
        if (best.empty()) break;
        out.baseline_selected = std::move(best);
        out.baseline_objective = best_value;
    }
    out.selected = out.baseline_selected;
    out.objective = out.baseline_objective;
    out.baseline_cost = cost(a, out.baseline_selected);
    if (o.solver != "discrete" && !out.time_budget_exhausted && !a.utilities.empty()) {
        State state;
        auto x = bits(a, out.baseline_selected);
        for (std::size_t i = 0; i < x.size(); ++i) {
            state.q.push_back(x[i] ? 1.0 : -1.0);
            // Fixed, visible excitation; no hidden seed, thermostat, training,
            // random acceptance law or claim of sampling a probability target.
            state.p.push_back(1.5 * std::sin(double(i + 1) * 2.399963229728653));
        }
        std::string failure;
        if (!energy(a, state, out.initial_energy, &failure)) {
            out.ok = false; out.status = "numerical_failure";
            out.reason = failure; ++out.numerical_failures;
        } else {
            out.final_energy = out.initial_energy;
            for (std::size_t step = 0; step < o.steps; ++step) {
                if (expired()) { out.time_budget_exhausted = true; break; }
                const double gamma = o.solver == "port_hamiltonian" ? o.damping : 0;
                if (!integrate_step(a, state, o.step_size, gamma, &failure) ||
                    !energy(a, state, out.final_energy, &failure)) {
                    out.ok = false; out.status = "numerical_failure";
                    out.reason = failure; ++out.numerical_failures; break;
                }
                ++out.steps_completed;
                out.max_energy_error = std::max(out.max_energy_error,
                    std::abs(out.final_energy - out.initial_energy));
                if ((step + 1) % o.sample_interval == 0 || step + 1 == o.steps) {
                    if (expired()) { out.time_budget_exhausted = true; break; }
                    auto proposal = project(a, state.q, &deadline);
                    if (expired()) { out.time_budget_exhausted = true; break; }
                    double value = discrete_objective(a, proposal);
                    ++out.proposals_evaluated;
                    if (!std::isfinite(value)) {
                        out.ok = false; out.status = "numerical_failure";
                        out.reason = "nonfinite or infeasible projected objective";
                        ++out.numerical_failures; break;
                    }
                    if (value > out.objective + 1e-12) {
                        out.objective = value; out.selected = std::move(proposal);
                    }
                }
            }
            if (out.ok && !out.time_budget_exhausted && out.steps_completed == o.steps) {
                out.steps_exhausted = true; out.status = "steps_exhausted";
            }
        }
    }
    if (out.time_budget_exhausted) {
        out.status = "time_budget_exhausted";
        out.reason = "bounded search stopped; feasible result is not an optimum certificate";
    }
    out.selected_cost = cost(a, out.selected);
    out.improved_over_baseline = out.objective > out.baseline_objective + 1e-12;
    for (std::size_t r = 0; r < a.requirement_weights.size(); ++r) {
        double missing = 1;
        for (auto i : out.selected) missing *= 1 - a.coverage[i][r];
        if (missing > 1e-9) out.unmet_requirements.push_back(r);
    }
    return finish();
}

// A joint state contains meaning alternatives, conditional preferences,
// obligations and evidence. The base objective is exactly the same objective
// used for bundles; only hard feasibility and projection gain joint structure.
// Unknown applicability is represented by a forbidden activation, never by a
// probability threshold silently promoting it to a fact.
struct JointProblem {
    Problem objective;
    std::vector<std::size_t> required, forbidden;
    std::vector<std::vector<std::size_t>> exactly_one;
    double constraint_weight = 4;
};

inline std::string validate(const JointProblem& j) {
    auto reason = validate(j.objective);
    if (!reason.empty()) return reason;
    const auto n = j.objective.utilities.size();
    if (!bounded(j.constraint_weight, 0, 1e6) || j.exactly_one.size() > 8)
        return "invalid joint constraint budget";
    for (const auto* indices : {&j.required, &j.forbidden}) {
        if (indices->size() > n) return "too many fixed variables";
        std::vector<unsigned char> seen(n, 0);
        for (auto i : *indices)
            if (i >= n || seen[i]++) return "invalid fixed variable";
    }
    for (auto i : j.required)
        if (std::find(j.forbidden.begin(), j.forbidden.end(), i) != j.forbidden.end())
            return "a joint variable is both required and forbidden";
    std::size_t combinations = 1;
    for (const auto& group : j.exactly_one) {
        if (group.empty() || group.size() > 16) return "invalid exactly-one group";
        std::vector<unsigned char> seen(n, 0);
        for (auto i : group) if (i >= n || seen[i]++) return "invalid group endpoint";
        combinations *= group.size();
        if (combinations > 256) return "joint projection exceeds 256 group combinations";
    }
    return {};
}

inline bool joint_feasible(const JointProblem& j, const std::vector<std::size_t>& selected) {
    if (!validate(j).empty() || !feasible(j.objective, selected)) return false;
    const auto x = bits(j.objective, selected);
    for (auto i : j.required) if (!x[i]) return false;
    for (auto i : j.forbidden) if (x[i]) return false;
    for (const auto& group : j.exactly_one) {
        std::size_t count = 0;
        for (auto i : group) count += x[i];
        if (count != 1) return false;
    }
    return true;
}

inline double joint_objective(const JointProblem& j, const std::vector<std::size_t>& selected) {
    return joint_feasible(j, selected) ? discrete_objective(j.objective, selected)
        : -std::numeric_limits<double>::infinity();
}

inline Evaluation evaluate_joint(const JointProblem& j, const std::vector<double>& q) {
    auto out = evaluate_continuous(j.objective, q);
    const auto reason = validate(j);
    if (!out.ok || !reason.empty()) { out.ok = false; out.reason = reason; return out; }
    std::vector<double> x(q.size()), d(q.size(), 0);
    for (std::size_t i = 0; i < q.size(); ++i) x[i] = sigmoid(q[i]);
    auto square = [&](double residual) { out.potential += .5 * j.constraint_weight * residual * residual; };
    for (auto i : j.required) {
        square(x[i] - 1); d[i] += j.constraint_weight * (x[i] - 1);
    }
    for (auto i : j.forbidden) { square(x[i]); d[i] += j.constraint_weight * x[i]; }
    for (const auto& group : j.exactly_one) {
        double residual = -1;
        for (auto i : group) residual += x[i];
        square(residual);
        for (auto i : group) d[i] += j.constraint_weight * residual;
    }
    // These smooth feasibility pressures vanish on every valid binary state.
    // They never relax the independent, exact projection/acceptance checks.
    for (auto edge : j.objective.dependencies) {
        const auto i = edge.first, k = edge.second;
        const double residual = x[i] * (1 - x[k]);
        square(residual);
        d[i] += j.constraint_weight * residual * (1 - x[k]);
        d[k] -= j.constraint_weight * residual * x[i];
    }
    for (auto edge : j.objective.hard_conflicts) {
        const auto i = edge.first, k = edge.second;
        const double residual = x[i] * x[k];
        square(residual);
        d[i] += j.constraint_weight * residual * x[k];
        d[k] += j.constraint_weight * residual * x[i];
    }
    for (std::size_t i = 0; i < q.size(); ++i)
        out.gradient[i] += d[i] * x[i] * (1 - x[i]);
    return out;
}

inline bool joint_energy(const JointProblem& j, const State& state, double& H) {
    auto v = evaluate_joint(j, state.q);
    if (!v.ok || state.p.size() != state.q.size()) return false;
    H = v.potential;
    for (double p : state.p) {
        if (!bounded(p, -1e6, 1e6)) return false;
        H += .5 * p * p;
    }
    return std::isfinite(H);
}

inline bool integrate_joint_step(const JointProblem& j, State& state, double h, double gamma = 0) {
    double unused;
    if (!bounded(std::abs(h), 1e-8, 1) || !bounded(gamma, 0, 100) ||
        !joint_energy(j, state, unused)) return false;
    State next = state;
    auto first = evaluate_joint(j, next.q);
    const double decay = std::exp(-gamma * h / 2);
    for (std::size_t i = 0; i < next.q.size(); ++i) {
        next.p[i] = decay * next.p[i] - .5 * h * first.gradient[i];
        next.q[i] += h * next.p[i];
    }
    auto second = evaluate_joint(j, next.q);
    if (!second.ok) return false;
    for (std::size_t i = 0; i < next.q.size(); ++i)
        next.p[i] = (next.p[i] - .5 * h * second.gradient[i]) * decay;
    if (!joint_energy(j, next, unused)) return false;
    state = std::move(next);
    return true;
}

inline std::vector<std::size_t> joint_project(const JointProblem& j, const std::vector<double>& q,
    const std::chrono::steady_clock::time_point* deadline = nullptr) {
    if (!validate(j).empty() || q.size() != j.objective.utilities.size()) return {};
    for (double v : q) if (!bounded(v, -1e6, 1e6)) return {};
    const auto& a = j.objective;
    std::vector<std::size_t> order(q.size());
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&](std::size_t i, std::size_t k) { return q[i] > q[k]; });
    std::vector<std::size_t> choices(j.exactly_one.size(), 0), best;
    double best_value = -std::numeric_limits<double>::infinity();
    bool done = false;
    while (!done && !deadline_reached(deadline)) {
        auto selected = j.required;
        for (std::size_t g = 0; g < choices.size(); ++g) selected.push_back(j.exactly_one[g][choices[g]]);
        auto x = bits(a, selected);
        for (std::size_t pass = 0; pass < x.size(); ++pass) {
            bool changed = false;
            for (auto edge : a.dependencies) if (x[edge.first] && !x[edge.second]) {
                x[edge.second] = 1; changed = true;
            }
            if (!changed) break;
        }
        selected.clear();
        for (std::size_t i = 0; i < x.size(); ++i) if (x[i]) selected.push_back(i);
        if (joint_feasible(j, selected)) {
            // q controls proposals. Strict objective improvement controls their
            // acceptance. Each interpretation branch starts from a fresh set.
            double value = joint_objective(j, selected);
            for (auto i : order) {
                if (deadline_reached(deadline)) break;
                if (q[i] <= 0) continue;
                auto attempt = add_closure(a, selected, i, deadline);
                if (!joint_feasible(j, attempt)) continue;
                double next_value = joint_objective(j, attempt);
                if (next_value > value + 1e-12) { selected = std::move(attempt); value = next_value; }
            }
            if (value > best_value + 1e-12) { best = selected; best_value = value; }
        }
        done = choices.empty();
        for (std::size_t g = 0; g < choices.size(); ++g) {
            if (++choices[g] < j.exactly_one[g].size()) break;
            choices[g] = 0;
            if (g + 1 == choices.size()) done = true;
        }
    }
    return best;
}

inline Result solve_joint(const JointProblem& j, const Options& o = {}) {
    const auto start = std::chrono::steady_clock::now();
    Result out;
    out.solver = o.solver; out.steps_requested = o.steps;
    auto finish = [&]() {
        out.elapsed_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
        return out;
    };
    out.reason = validate(j);
    if (out.reason.empty()) out.reason = validate(o);
    if (!out.reason.empty()) { out.status = "invalid_joint_problem"; return finish(); }
    const auto deadline = start + std::chrono::duration_cast<std::chrono::steady_clock::duration>(
        std::chrono::duration<double, std::milli>(o.deadline_ms));
    // The discrete arm uses all positive-utility additions in each admissible
    // interpretation branch. It is a bounded heuristic, not an optimum claim.
    std::vector<double> drive(j.objective.utilities.size(), 1);
    out.baseline_selected = joint_project(j, drive, &deadline);
    out.baseline_complete = !deadline_reached(&deadline);
    out.baseline_objective = joint_objective(j, out.baseline_selected);
    if (!std::isfinite(out.baseline_objective)) {
        out.baseline_objective = 0;
        out.status = out.baseline_complete ? "infeasible" : "time_budget_exhausted";
        out.reason = "no feasible joint assignment found within bounded projection";
        out.time_budget_exhausted = !out.baseline_complete;
        return finish();
    }
    out.ok = true; out.status = "completed";
    out.selected = out.baseline_selected; out.objective = out.baseline_objective;
    out.baseline_cost = cost(j.objective, out.baseline_selected);
    State state;
    const auto selected_bits = bits(j.objective, out.selected);
    for (std::size_t i = 0; i < selected_bits.size(); ++i) {
        state.q.push_back(selected_bits[i] ? 1.0 : -1.0);
        state.p.push_back(1.5 * std::sin(double(i + 1) * 2.399963229728653));
    }
    joint_energy(j, state, out.initial_energy);
    out.final_energy = out.initial_energy;
    if (o.solver != "discrete") for (std::size_t step = 0; step < o.steps; ++step) {
        if (deadline_reached(&deadline)) { out.time_budget_exhausted = true; break; }
        if (!integrate_joint_step(j, state, o.step_size, o.solver == "port_hamiltonian" ? o.damping : 0) ||
            !joint_energy(j, state, out.final_energy)) {
            out.ok = false; out.status = "numerical_failure"; ++out.numerical_failures; break;
        }
        ++out.steps_completed;
        out.max_energy_error = std::max(out.max_energy_error, std::abs(out.final_energy - out.initial_energy));
        if ((step + 1) % o.sample_interval == 0 || step + 1 == o.steps) {
            auto proposal = joint_project(j, state.q, &deadline);
            ++out.proposals_evaluated;
            const double value = joint_objective(j, proposal);
            if (value > out.objective + 1e-12) { out.selected = std::move(proposal); out.objective = value; }
        }
    }
    out.final_q = state.q; out.final_p = state.p;
    out.selected_cost = cost(j.objective, out.selected);
    out.improved_over_baseline = out.objective > out.baseline_objective + 1e-12;
    if (deadline_reached(&deadline)) out.time_budget_exhausted = true;
    if (out.time_budget_exhausted) out.status = "time_budget_exhausted";
    else if (o.solver != "discrete" && out.ok) { out.steps_exhausted = true; out.status = "steps_exhausted"; }
    return finish();
}

} // namespace anisguard_dynamics
#endif
