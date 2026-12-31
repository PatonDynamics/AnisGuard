#include "../src/core/experimental_controller_dynamics.hpp"
#include <cassert>
#include <iostream>
using namespace anisguard_dynamics;
int main() {
    JointProblem j;
    auto& a = j.objective;
    a.utilities = {.4, .2, .1, .1, .1};
    a.costs = {0,0,0,1,1}; a.coverage = {{},{},{},{},{}};
    a.dependencies = {{2,1},{1,2}}; a.rewards = {{2,4,3},{0,3,.5}};
    a.conditional_coverage = {{2,{3,4},1.7}};
    a.max_items = 5; a.max_cost = 2; j.exactly_one = {{0,1}};
    j.forbidden = {3};
    State state{{-.4,.7,-.2,.3,-.8},{.2,-.1,.3,.2,-.2}};
    auto e = evaluate_joint(j, state.q); assert(e.ok);
    for (std::size_t i = 0; i < state.q.size(); ++i) {
        auto plus = state.q, minus = state.q; plus[i] += 1e-6; minus[i] -= 1e-6;
        double finite = (evaluate_joint(j,plus).potential - evaluate_joint(j,minus).potential) / 2e-6;
        assert(std::abs(finite - e.gradient[i]) < 2e-8);
    }
    auto initial = state; double H0, H1; assert(joint_energy(j,state,H0));
    for (int i = 0; i < 1000; ++i) assert(integrate_joint_step(j,state,.001));
    assert(joint_energy(j,state,H1)); assert(std::abs(H1-H0) < 1e-5);
    for (int i = 0; i < 1000; ++i) assert(integrate_joint_step(j,state,-.001));
    for (std::size_t i=0; i<state.q.size();++i) {
        assert(std::abs(state.q[i]-initial.q[i]) < 1e-10);
        assert(std::abs(state.p[i]-initial.p[i]) < 1e-10);
    }
    auto projection = joint_project(j, {1,1,1,100,1});
    assert(joint_feasible(j,projection));
    double exact = -1e99;
    for (unsigned mask=0; mask<32; ++mask) {
        std::vector<std::size_t> x;
        for (std::size_t i=0;i<5;++i) if (mask & (1U<<i)) x.push_back(i);
        exact = std::max(exact,joint_objective(j,x));
    }
    for (const auto* solver : {"discrete","hamiltonian","port_hamiltonian"}) {
        Options o; o.solver = solver; o.deadline_ms=1000;
        auto result=solve_joint(j,o); assert(result.ok);
        assert(joint_feasible(j,result.selected));
        assert(std::abs(result.objective-exact)<1e-10);
        assert(result.objective>=result.baseline_objective);
        if (o.solver!="discrete") assert(result.steps_completed==128);
    }
    // Damping changes actual momenta, while both routes retain feasible output.
    auto conservative=initial, damped=initial;
    assert(integrate_joint_step(j,conservative,.01,0));
    assert(integrate_joint_step(j,damped,.01,.3));
    assert(conservative.p != damped.p);
    std::cout << "joint numeric checks passed\n";
}
