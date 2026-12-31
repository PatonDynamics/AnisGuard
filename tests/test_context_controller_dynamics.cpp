#include "../src/core/experimental_controller_dynamics.hpp"
#include <iostream>
#include <stdexcept>

using namespace anisguard_dynamics;

static void check(bool value, const std::string& why) {
    if (!value) throw std::runtime_error(why);
}

static void close(double a, double b, double tolerance, const std::string& why) {
    check(std::isfinite(a) && std::isfinite(b) && std::abs(a - b) <= tolerance, why);
}

static Problem tiny() {
    Problem p;
    p.utilities = {.2, .1, .1}; p.costs = {1, 1, 1};
    p.coverage = {{1, 0}, {0, 1}, {.5, .5}};
    p.requirement_weights = {3, 3}; p.max_items = 2; p.max_cost = 2;
    p.dependencies = {{1, 0}}; p.hard_conflicts = {{0, 2}};
    p.conflicts = {{0, 1, .2}}; p.redundancy = {{0, 1, .1}};
    return p;
}

static double enumerate(const Problem& p) {
    double best = 0;
    for (std::size_t mask = 0; mask < (std::size_t(1) << p.utilities.size()); ++mask) {
        std::vector<std::size_t> selected;
        for (std::size_t i = 0; i < p.utilities.size(); ++i)
            if ((mask >> i) & 1) selected.push_back(i);
        best = std::max(best, discrete_objective(p, selected));
    }
    return best;
}

int main() {
    try {
        Problem p = tiny();
        check(validate(p).empty(), "valid fixture refused");
        check(!feasible(p, {1}), "dependency dropped");
        check(!feasible(p, {0, 2}), "hard conflict accepted");
        check(!feasible(p, {0, 0}), "duplicate accepted");
        check(!feasible(p, {99}), "invalid index accepted");
        check(project(p, {1, 3, 2}) == std::vector<std::size_t>({0, 1}),
              "projection did not preserve dependency closure/conflict");
        close(discrete_objective(p, {0, 1}), 5.8, 1e-12, "known objective");
        Options options; options.deadline_ms = 2000;
        for (const std::string mode : {"discrete", "hamiltonian", "port_hamiltonian"}) {
            options.solver = mode;
            auto r = solve(p, options);
            check(r.ok && feasible(p, r.selected), "solver returned infeasible set");
            close(r.objective, enumerate(p), 1e-12, "tiny enumerated answer missed");
            close(r.baseline_objective, r.objective, 1e-12, "common baseline changed");
            check(r.baseline_selected == std::vector<std::size_t>({0, 1}), "known IDs");
            check(r.unmet_requirements.empty(), "covered requirement reported missing");
            check(mode == "discrete" || (r.steps_exhausted && r.steps_completed == options.steps),
                  "finite trajectory did not report exhausted steps");
        }

        // Partial differentiable coverage, both penalty types, cost and
        // confinement participate in the independently differenced gradient.
        p.hard_conflicts.clear(); p.dependencies.clear();
        p.coverage = {{.2, .7}, {1, .1}, {.5, .8}};
        std::vector<double> q = {-.7, .3, 1.2};
        auto v = evaluate_continuous(p, q);
        check(v.ok, "potential refused");
        double gradient_error = 0;
        for (std::size_t i = 0; i < q.size(); ++i) {
            auto plus = q, minus = q;
            plus[i] += 1e-6; minus[i] -= 1e-6;
            double difference = (evaluate_continuous(p, plus).potential -
                                 evaluate_continuous(p, minus).potential) / 2e-6;
            gradient_error = std::max(gradient_error, std::abs(v.gradient[i] - difference));
            close(v.gradient[i], difference, 2e-8, "analytic gradient mismatch");
        }

        Problem oscillator;
        oscillator.utilities = {0, 0}; oscillator.costs = {0, 0};
        oscillator.coverage = {{}, {}}; oscillator.confinement = 2;
        oscillator.cost_weight = 0;
        State original{{.3, -.6}, {1.2, .2}}, state = original;
        double H0 = 0, H = 0, drift = 0;
        check(energy(oscillator, state, H0), "oscillator initial energy");
        for (int t = 0; t < 10000; ++t) {
            check(integrate_step(oscillator, state, .01), "conservative step");
            check(energy(oscillator, state, H), "conservative energy");
            drift = std::max(drift, std::abs(H - H0));
        }
        check(drift < 1e-4, "stable known oscillator energy drift bound");
        for (int t = 0; t < 10000; ++t)
            check(integrate_step(oscillator, state, -.01), "reverse integration step");
        for (std::size_t i = 0; i < 2; ++i) {
            close(state.q[i], original.q[i], 2e-11, "coordinate recovery");
            close(state.p[i], original.p[i], 2e-11, "momentum recovery");
        }
        // Local Jacobian determinant is one for a one-dimensional symplectic
        // step (finite-difference check independent of forward/backward replay).
        Problem one;
        one.utilities = {0}; one.costs = {0}; one.coverage = {{}};
        one.confinement = 2; one.cost_weight = 0;
        auto mapped = [&](double q0, double p0) {
            State s{{q0}, {p0}};
            check(integrate_step(one, s, .08), "Jacobian step"); return s;
        };
        const double e = 1e-6;
        auto qa = mapped(.3 + e, 1.2), qb = mapped(.3 - e, 1.2);
        auto pa = mapped(.3, 1.2 + e), pb = mapped(.3, 1.2 - e);
        double determinant = ((qa.q[0] - qb.q[0]) * (pa.p[0] - pb.p[0]) -
                              (pa.q[0] - pb.q[0]) * (qa.p[0] - qb.p[0])) / (4 * e * e);
        close(determinant, 1, 2e-9, "symplectic area determinant");

        // Free damped momentum has a closed form; no discrete monotonicity
        // assertion is made for arbitrary potentials or step sizes.
        one.confinement = 0;
        State drag{{.7}, {2}};
        for (int t = 0; t < 20; ++t)
            check(integrate_step(one, drag, .1, .4), "damped free step");
        close(drag.p[0], 2 * std::exp(-.8), 1e-13, "exact friction momentum");
        close(drag.q[0], .7 + 2 / .4 * (1 - std::exp(-.8)), .001,
              "split free-friction coordinate error");
        check(energy(one, drag, H), "damped energy");
        close(H, 2 * std::exp(-1.6), 1e-13, "known dissipated energy");
        State infinitesimal{{.7}, {2}};
        check(integrate_step(one, infinitesimal, 1e-6, .4), "energy balance step");
        check(energy(one, infinitesimal, H), "energy balance evaluation");
        close((H - 2) / 1e-6, -.4 * 4, 2e-6, "continuous dissipation limit");
        State a = original, b = original;
        check(integrate_step(oscillator, a, .08, 0), "zero damping step");
        check(integrate_step(oscillator, b, .08), "conservative equivalent step");
        check(a.q == b.q && a.p == b.p, "zero damping must equal conservative map");

        Problem cycle = tiny(); cycle.hard_conflicts.clear();
        cycle.dependencies = {{0, 1}, {1, 0}};
        check(add_closure(cycle, {}, 1) == std::vector<std::size_t>({0, 1}),
              "cyclic dependency closure");
        cycle.max_items = 1;
        check(add_closure(cycle, {}, 1).empty(), "infeasible closure was truncated");

        options.solver = "hamiltonian"; options.deadline_ms = 0;
        auto timeout = solve(p, options);
        check(timeout.ok && timeout.time_budget_exhausted && !timeout.baseline_complete &&
              timeout.status == "time_budget_exhausted" && feasible(p, timeout.selected),
              "zero deadline did not report feasible partial result");
        options.deadline_ms = 2000; options.steps = 0;
        auto zero = solve(p, options);
        check(zero.ok && zero.steps_completed == 0 && zero.steps_exhausted &&
              zero.selected == zero.baseline_selected, "zero step budget fabricated proposals");
        options.steps = 4097;
        check(!solve(p, options).ok, "unbounded step count accepted");
        options.steps = 16; options.step_size = std::numeric_limits<double>::quiet_NaN();
        check(solve(p, options).status == "invalid_options", "NaN step accepted");
        options.step_size = .08;
        Problem invalid = p; invalid.costs[0] = std::numeric_limits<double>::infinity();
        check(solve(invalid, options).status == "invalid_problem", "infinite cost accepted");
        invalid = p; invalid.coverage[0].clear();
        check(solve(invalid, options).status == "invalid_problem", "ragged coverage accepted");
        invalid = p; invalid.dependencies.push_back({0, 99});
        check(solve(invalid, options).status == "invalid_problem", "bad edge accepted");
        invalid = p; invalid.utilities.resize(65);
        check(solve(invalid, options).status == "invalid_problem", "unbounded dimension accepted");
        State bad{{0}, {std::numeric_limits<double>::infinity()}}, before = bad;
        check(!integrate_step(one, bad, .1) && bad.q == before.q && bad.p == before.p,
              "numerical failure was hidden or state changed");
        one.confinement = 1e6;
        State finite_failure{{1e6}, {1e6}}, snapshot = finite_failure;
        check(!integrate_step(one, finite_failure, 1) && finite_failure.q == snapshot.q &&
              finite_failure.p == snapshot.p, "finite unbounded step did not fail atomically");
        auto failed = solve(one, options);
        check(!failed.ok && failed.status == "numerical_failure" && failed.numerical_failures == 1 &&
              feasible(one, failed.selected), "solver did not disclose finite numerical refusal");

        // A packing trap gives greedy a deliberately suboptimal feasible set.
        // Physics proposals may improve it; they never replace it with a loss.
        Problem trap;
        trap.utilities = {.3, .1, .1}; trap.costs = {6, 4, 4};
        trap.coverage = {{1, 1, 0, 0}, {1, 0, 1, 0}, {0, 1, 0, 1}};
        trap.requirement_weights = {3, 3, 3, 3}; trap.max_items = 2; trap.max_cost = 8;
        options.steps = 512; options.step_size = .08;
        auto trapped = solve(trap, options);
        check(trapped.ok && trapped.objective >= trapped.baseline_objective &&
              trapped.objective <= enumerate(trap) + 1e-10,
              "proposal selection violated its measured objective contract");
        check(trapped.improved_over_baseline && trapped.proposals_evaluated > 0,
              "known packing-trap trajectory did not generate an improvement");
        std::cout << "{\"ok\":true,\"gradient_max_abs_error\":" << gradient_error
                  << ",\"conservative_energy_max_abs_error\":" << drift
                  << ",\"area_determinant\":" << determinant
                  << ",\"trap_baseline_objective\":" << trapped.baseline_objective
                  << ",\"trap_proposal_objective\":" << trapped.objective
                  << ",\"trap_enumerated_objective\":" << enumerate(trap) << "}\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "controller dynamics check failed: " << e.what() << '\n';
        return 1;
    }
}
