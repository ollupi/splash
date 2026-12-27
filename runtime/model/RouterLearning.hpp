#pragma once

#include "model/LookupProposals.hpp"
#include "model/VerifyBudget.hpp"

#include <cstdint>
#include <filesystem>
#include <string_view>

namespace splash::model {

// Owned by the decode runtime. Only the execution thread mutates its predictors.
class RouterLearning final {
public:
  RouterLearning(VerifyBudget &budget, LookupAcceptance &lookup, std::string_view fingerprint) noexcept;
  ~RouterLearning();
  RouterLearning(const RouterLearning &) = delete;
  RouterLearning &operator=(const RouterLearning &) = delete;

  void observed() noexcept;
  void flush() noexcept;

private:
  void restore();
  void save();
  VerifyBudget &budget_;
  LookupAcceptance &lookup_;
  std::filesystem::path file_;
  int lock_ = -1;
  uint64_t resumes_ = 0;
  uint32_t dirty_ = 0;
};

} // namespace splash::model
