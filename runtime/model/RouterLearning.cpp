#include "model/RouterLearning.hpp"
#include "StderrLine.hpp"

#include <CommonCrypto/CommonDigest.h>
#include <array>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <stdexcept>
#include <string>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

namespace splash::model {
namespace {
constexpr std::string_view kMagic = "SPLRT001";
constexpr uint32_t kInterval = VerifyBudget::kRefitCycles * 4;
constexpr size_t kLimit = 128 * 1024;
static_assert(VerifyBudget::kPositions == 7);
static_assert(LookupAcceptance::kLengthBuckets == 6 && LookupAcceptance::kDepthBuckets == 6 &&
              LookupAcceptance::kAgreements == 4);

struct Descriptor {
  int fd;
  ~Descriptor() { if (fd >= 0) ::close(fd); }
};

void check(bool ok) {
  if (!ok)
    throw std::runtime_error("invalid or incomplete router checkpoint");
}

std::string digest(std::string_view data) {
  std::array<unsigned char, CC_SHA256_DIGEST_LENGTH> bytes{};
  CC_SHA256(data.data(), static_cast<CC_LONG>(data.size()), bytes.data());
  return {reinterpret_cast<const char *>(bytes.data()), bytes.size()};
}

// Version 1 is little-endian on Apple Silicon. Encode fields, never native struct padding.
template <typename T> void put(std::string &out, T value) {
  out.append(reinterpret_cast<const char *>(&value), sizeof(value));
}

struct Reader {
  std::string_view data;

  std::string_view take(size_t n) {
    check(n <= data.size());
    const auto result = data.substr(0, n);
    data.remove_prefix(n);
    return result;
  }

  template <typename T> T get() {
    T value;
    std::memcpy(&value, take(sizeof(T)).data(), sizeof(T));
    return value;
  }
};
} // namespace

RouterLearning::RouterLearning(VerifyBudget &budget, LookupAcceptance &lookup,
                               std::string_view fingerprint) noexcept
    : budget_(budget), lookup_(lookup) {
  const char *root = std::getenv("SPLASH_LEARNING_DIR");
  if (!root || !*root)
    return;
  try {
    check(fingerprint.size() == 64 && fingerprint.find_first_not_of("0123456789abcdef") == fingerprint.npos);
    file_ = std::filesystem::path(root) / (std::string(fingerprint) + ".router");
    check(file_.is_absolute());
    lock_ = ::open((file_.string() + ".lock").c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (lock_ < 0 || ::flock(lock_, LOCK_EX | LOCK_NB) != 0) {
      if (lock_ >= 0)
        ::close(lock_);
      lock_ = -1;
      logLine("Router checkpoint unavailable or busy; learning in memory only");
      return;
    }
    if (std::filesystem::exists(file_)) {
      restore();
      logLine("Router restored ", budget_.cycles_, " cycles, labels ", budget_.labels_[0].size(), "/",
              budget_.labels_[1].size(), ", resume ", resumes_);
    }
  } catch (...) {
    logLine("Router checkpoint rejected; using initial calibration");
  }
}

RouterLearning::~RouterLearning() {
  flush();
  if (lock_ >= 0)
    ::close(lock_);
}

void RouterLearning::observed() noexcept {
  if (lock_ >= 0 && ++dirty_ >= kInterval)
    flush();
}

void RouterLearning::flush() noexcept {
  if (lock_ < 0 || !dirty_)
    return;
  dirty_ = 0;
  try {
    save();
  } catch (...) {
    logLine("Router checkpoint write failed; inference continues");
  }
}

void RouterLearning::save() {
  std::string out(kMagic);
  out.reserve(90000);
  put(out, budget_.cycles_);
  put(out, resumes_);
  for (const auto &labels : budget_.labels_)
    put(out, static_cast<uint32_t>(labels.size()));
  out += file_.stem().string();
  for (bool samples : {false, true}) {
    const auto &a = budget_.acceptance_[samples];
    put(out, a.slope);
    for (float v : a.intercepts)
      put(out, v);
    for (const auto &label : budget_.labels(samples)) {
      put(out, static_cast<uint8_t>(label.position));
      put(out, static_cast<uint8_t>(label.accepted));
      put(out, label.feature);
      put(out, label.cap);
    }
    for (const auto &depths : lookup_.counts_[samples])
      for (const auto &agreements : depths)
        for (const auto &cell : agreements) {
          put(out, cell.accepted);
          put(out, cell.labels);
        }
  }
  out += digest(out);
  check(out.size() <= kLimit);
  std::string name = file_.string() + ".tmp.XXXXXX";
  Descriptor f{::mkstemp(name.data())};
  check(f.fd >= 0);
  try {
    std::string_view remaining(out);
    while (!remaining.empty()) {
      const ssize_t n = ::write(f.fd, remaining.data(), remaining.size());
      check(n > 0);
      remaining.remove_prefix(static_cast<size_t>(n));
    }
    check(::fsync(f.fd) == 0 && ::rename(name.c_str(), file_.c_str()) == 0);
  } catch (...) {
    ::unlink(name.c_str());
    throw;
  }
}

void RouterLearning::restore() {
  Descriptor f{::open(file_.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)};
  struct stat info{};
  check(f.fd >= 0 && ::fstat(f.fd, &info) == 0 && S_ISREG(info.st_mode) && info.st_uid == ::getuid() &&
        info.st_size >= CC_SHA256_DIGEST_LENGTH && info.st_size <= static_cast<off_t>(kLimit));
  std::string contents(static_cast<size_t>(info.st_size), '\0');
  size_t offset = 0;
  while (offset < contents.size()) {
    const ssize_t n = ::read(f.fd, contents.data() + offset, contents.size() - offset);
    check(n > 0);
    offset += static_cast<size_t>(n);
  }
  Reader r{std::string_view(contents).substr(0, contents.size() - CC_SHA256_DIGEST_LENGTH)};
  check(digest(r.data) == std::string_view(contents).substr(r.data.size()));
  check(r.take(kMagic.size()) == kMagic);
  VerifyBudget budget;
  LookupAcceptance lookup;
  budget.cycles_ = r.get<uint64_t>();
  const auto resumes = r.get<uint64_t>();
  const std::array sizes{r.get<uint32_t>(), r.get<uint32_t>()};
  check(r.take(64) == file_.stem().string());
  for (bool samples : {false, true}) {
    auto &a = budget.acceptance_[samples];
    a.slope = r.get<float>();
    check(std::abs(a.slope) < 100);
    for (auto &v : a.intercepts) {
      v = r.get<float>();
      check(std::abs(v) < 100);
    }
    check(sizes[samples] <= VerifyBudget::kLabels);
    auto &labels = budget.labels_[samples];
    labels.reserve(sizes[samples]);
    for (uint32_t i = 0; i < sizes[samples]; ++i) {
      const auto pos = r.get<uint8_t>(), accepted = r.get<uint8_t>();
      const float feature = r.get<float>(), cap = r.get<float>();
      check(pos < VerifyBudget::kPositions && accepted <= 1 && std::abs(feature) < 14 && cap >= 0 && cap <= 1);
      labels.push_back({pos, feature, accepted != 0, cap});
    }
    for (auto &depths : lookup.counts_[samples])
      for (auto &agreements : depths)
        for (auto &cell : agreements) {
          cell.accepted = r.get<double>();
          cell.labels = r.get<double>();
          check(cell.accepted >= 0 && cell.accepted <= cell.labels && cell.labels < 1e6);
        }
  }
  check(r.data.empty());
  // Labels were serialized oldest first, so both ring cursors start at zero.
  budget_ = std::move(budget);
  lookup_ = std::move(lookup);
  resumes_ = resumes + 1;
}

} // namespace splash::model
