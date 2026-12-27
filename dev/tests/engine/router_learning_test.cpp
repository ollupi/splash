#include "model/RouterLearning.hpp"
#include <cassert>
#include <cstdlib>
#include <filesystem>
#include <unistd.h>
#include <fstream>
#include <iostream>

using namespace splash::model;
namespace fs = std::filesystem;

int main() {
  char pattern[] = "/tmp/ollupi-router-XXXXXX";
  const char *root = mkdtemp(pattern);
  assert(root);
  setenv("SPLASH_LEARNING_DIR", root, 1);
  const std::string key(64, 'a');
  auto file = fs::path(root) / (key + ".router");
  VerifyBudget baseline;
  LookupAcceptance history;
  auto add = [](VerifyBudget &b, LookupAcceptance &h, uint32_t step) {
    std::array<VerifyBudget::Lane, 1> lane{};
    lane[0].samples = step % 2;
    for (uint32_t i = 0; i < 9; ++i)
      lane[0].labels.push_back({i % 7, float((step + i) % 10) / 3, (step + i) % 4 != 1, 1});
    b.observe(lane);
    std::array agreements{LookupAgreement::Top, LookupAgreement::Absent};
    h.observe(step % 2, 5, agreements, step % 3);
  };
  {
    RouterLearning session(baseline, history, key);
    for (uint32_t i = 0; i < 959; ++i) {
      add(baseline, history, i);
      session.observed();
      if (i == 255) assert(fs::exists(file));
    }
    VerifyBudget competing;
    LookupAcceptance copies;
    RouterLearning other(competing, copies, key);
    assert(competing.labels(false).empty());
    other.observed();
  }
  assert(fs::file_size(file) < 128 * 1024);
  {
    VerifyBudget resumed;
    LookupAcceptance restored;
    RouterLearning session(resumed, restored, key);
    for (uint32_t i = 959; i < 962; ++i) {
      for (const bool sample : {false, true}) {
        assert(resumed.labels(sample).size() == VerifyBudget::kLabels);
        assert(resumed.labels(sample) == baseline.labels(sample));
        assert(resumed.acceptance(sample) == baseline.acceptance(sample));
        assert(restored.chances(sample, 5, 7) == history.chances(sample, 5, 7));
      }
      add(baseline, history, i);
      add(resumed, restored, i);
      session.observed();
    }
  }
  {
    VerifyBudget fresh;
    LookupAcceptance h;
    RouterLearning other(fresh, h, std::string(64, 'b'));
    assert(fresh.labels(false).empty());
  }
  std::ofstream(file, std::ios::binary) << "truncated";
  {
    VerifyBudget fresh;
    LookupAcceptance h;
    RouterLearning session(fresh, h, key);
    assert(fresh.labels(false).empty());
    add(fresh, h, 0);
    session.observed();
  }
  assert(fs::file_size(file) > 4096);
  fs::remove_all(root);
  std::cout << "router checkpoint tests passed\n";
}
