// -*- mode:C++; tab-width:8; c-basic-offset:2; indent-tabs-mode:nil -*-
// vim: ts=8 sw=2 sts=2 expandtab

/*
 * Ceph - scalable distributed file system
 *
 * This is free software; you can redistribute it and/or
 * modify it under the terms of the GNU Lesser General Public
 * License version 2.1, as published by the Free Software
 * Foundation.  See file COPYING.
 *
 */

/*
 * The immutable flag of a file or of a directory (chattr +i), that the
 * ceph.immutable vxattr sets and clears.
 */

#include "include/compat.h"
#include "gtest/gtest.h"
#include "include/cephfs/libcephfs.h"
#include "include/stat.h"
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
#include <utime.h>
#include <sys/types.h>
#include <sys/stat.h>

#ifdef __linux__
#include <sys/xattr.h>
#endif

#include <string>

namespace {

const char *IMMUTABLE = "ceph.immutable";

// Mount as uid:gid. Only root changes the immutable flag.
struct ceph_mount_info *mount_as(uid_t uid, gid_t gid)
{
  struct ceph_mount_info *cmount = nullptr;
  UserPerm *perms = ceph_userperm_new(uid, gid, 0, NULL);

  EXPECT_EQ(0, ceph_create(&cmount, NULL));
  EXPECT_EQ(0, ceph_conf_read_file(cmount, NULL));
  EXPECT_EQ(0, ceph_conf_parse_env(cmount, NULL));
  // ceph_init() sets the permissions of the mount to those of the process
  EXPECT_EQ(0, ceph_init(cmount));
  EXPECT_EQ(0, ceph_mount_perms_set(cmount, perms));
  ceph_userperm_destroy(perms);
  EXPECT_EQ(0, ceph_mount(cmount, "/"));
  return cmount;
}

// A directory of its own for the test, that everyone can write to.
std::string make_test_dir(struct ceph_mount_info *cmount, const char *name)
{
  std::string dir = std::string("/immutable_") + name + "_" +
    std::to_string(getpid());
  EXPECT_EQ(0, ceph_mkdir(cmount, dir.c_str(), 0777));
  EXPECT_EQ(0, ceph_chmod(cmount, dir.c_str(), 0777));
  return dir;
}

void create_file(struct ceph_mount_info *cmount, const std::string& path)
{
  int fd = ceph_open(cmount, path.c_str(), O_CREAT|O_EXCL|O_WRONLY, 0666);
  ASSERT_LE(0, fd);
  ASSERT_EQ(4, ceph_write(cmount, fd, "data", 4, 0));
  ASSERT_EQ(0, ceph_close(cmount, fd));
}

int set_immutable(struct ceph_mount_info *cmount, const std::string& path,
                  const char *value)
{
  return ceph_setxattr(cmount, path.c_str(), IMMUTABLE, value, strlen(value),
                       0);
}

bool is_immutable(struct ceph_mount_info *cmount, const std::string& path)
{
  char value[8];
  int r = ceph_getxattr(cmount, path.c_str(), IMMUTABLE, value, sizeof(value));
  EXPECT_EQ(1, r);
  return r == 1 && value[0] == '1';
}

} // anonymous namespace

TEST(LibCephFS, ImmutableFile) {
  struct ceph_mount_info *cmount = mount_as(0, 0);
  std::string dir = make_test_dir(cmount, "file");
  std::string file = dir + "/file";
  std::string link = dir + "/link";
  std::string other = dir + "/other";
  struct utimbuf times = { 1, 1 };
  char buf[4];

  create_file(cmount, file);
  create_file(cmount, other);
  ASSERT_EQ(0, ceph_link(cmount, file.c_str(), link.c_str()));
  ASSERT_EQ(0, ceph_setxattr(cmount, file.c_str(), "user.test", "x", 1, 0));
  ASSERT_FALSE(is_immutable(cmount, file));

  // open for writing, and with data to flush, when the flag is set
  int wfd = ceph_open(cmount, file.c_str(), O_RDWR, 0);
  ASSERT_LE(0, wfd);
  ASSERT_EQ(4, ceph_write(cmount, wfd, "DATA", 4, 0));

  ASSERT_EQ(0, set_immutable(cmount, file, "1"));
  ASSERT_TRUE(is_immutable(cmount, file));
  // setting it again changes nothing
  ASSERT_EQ(0, set_immutable(cmount, file, "true"));

  // the data
  ASSERT_EQ(-EPERM, ceph_write(cmount, wfd, "more", 4, 0));
  ASSERT_EQ(-EPERM, ceph_ftruncate(cmount, wfd, 0));
  ASSERT_EQ(-EPERM, ceph_open(cmount, file.c_str(), O_WRONLY, 0));
  ASSERT_EQ(-EPERM, ceph_open(cmount, file.c_str(), O_RDWR, 0));
  ASSERT_EQ(-EPERM, ceph_open(cmount, file.c_str(), O_RDONLY|O_TRUNC, 0));
  ASSERT_EQ(-EPERM, ceph_open(cmount, file.c_str(), O_CREAT|O_WRONLY, 0666));
  ASSERT_EQ(-EPERM, ceph_truncate(cmount, file.c_str(), 0));

  // the attributes
  ASSERT_EQ(-EPERM, ceph_chmod(cmount, file.c_str(), 0600));
  ASSERT_EQ(-EPERM, ceph_chown(cmount, file.c_str(), 1, 1));
  ASSERT_EQ(-EPERM, ceph_utime(cmount, file.c_str(), &times));
  ASSERT_EQ(-EPERM, ceph_setxattr(cmount, file.c_str(), "user.test", "y", 1,
                                  0));
  ASSERT_EQ(-EPERM, ceph_removexattr(cmount, file.c_str(), "user.test"));
  ASSERT_EQ(-EPERM, ceph_setxattr(cmount, file.c_str(),
                                  "ceph.file.layout.stripe_unit", "65536", 5,
                                  0));

  // the links, through either name
  ASSERT_EQ(-EPERM, ceph_unlink(cmount, file.c_str()));
  ASSERT_EQ(-EPERM, ceph_unlink(cmount, link.c_str()));
  ASSERT_EQ(-EPERM, ceph_link(cmount, file.c_str(), (dir + "/link2").c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, file.c_str(), (dir + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, other.c_str(), file.c_str()));

  // reading is unaffected, and what was written before the flag is there
  int rfd = ceph_open(cmount, file.c_str(), O_RDONLY, 0);
  ASSERT_LE(0, rfd);
  ASSERT_EQ(4, ceph_read(cmount, rfd, buf, sizeof(buf), 0));
  ASSERT_EQ(0, memcmp(buf, "DATA", 4));
  ASSERT_EQ(0, ceph_close(cmount, rfd));
  ASSERT_EQ(1, ceph_getxattr(cmount, file.c_str(), "user.test", buf,
                             sizeof(buf)));
  ASSERT_EQ('x', buf[0]);

  // and all of it is possible again once the flag is cleared
  ASSERT_EQ(0, set_immutable(cmount, file, "0"));
  ASSERT_FALSE(is_immutable(cmount, file));
  ASSERT_EQ(4, ceph_write(cmount, wfd, "more", 4, 0));
  ASSERT_EQ(0, ceph_close(cmount, wfd));
  ASSERT_EQ(0, ceph_chmod(cmount, file.c_str(), 0600));
  ASSERT_EQ(0, ceph_removexattr(cmount, file.c_str(), "user.test"));
  ASSERT_EQ(0, ceph_rename(cmount, other.c_str(), file.c_str()));

  // removing the vxattr clears the flag too
  ASSERT_EQ(0, set_immutable(cmount, file, "1"));
  ASSERT_EQ(-EPERM, ceph_unlink(cmount, file.c_str()));
  ASSERT_EQ(0, ceph_removexattr(cmount, file.c_str(), IMMUTABLE));
  ASSERT_FALSE(is_immutable(cmount, file));

  ASSERT_EQ(0, ceph_unlink(cmount, file.c_str()));
  ASSERT_EQ(0, ceph_unlink(cmount, link.c_str()));
  ASSERT_EQ(0, ceph_rmdir(cmount, dir.c_str()));
  ceph_shutdown(cmount);
}

TEST(LibCephFS, ImmutableDir) {
  struct ceph_mount_info *cmount = mount_as(0, 0);
  std::string top = make_test_dir(cmount, "dir");
  std::string dir = top + "/dir";
  std::string file = dir + "/file";
  std::string subdir = dir + "/subdir";
  std::string empty = top + "/empty";
  std::string outside = top + "/outside";

  ASSERT_EQ(0, ceph_mkdir(cmount, dir.c_str(), 0777));
  ASSERT_EQ(0, ceph_mkdir(cmount, subdir.c_str(), 0777));
  ASSERT_EQ(0, ceph_mkdir(cmount, empty.c_str(), 0777));
  create_file(cmount, file);
  create_file(cmount, outside);

  ASSERT_EQ(0, set_immutable(cmount, dir, "1"));
  ASSERT_TRUE(is_immutable(cmount, dir));
  ASSERT_EQ(0, set_immutable(cmount, empty, "1"));

  // no entry is added
  ASSERT_EQ(-EPERM, ceph_open(cmount, (dir + "/new").c_str(),
                              O_CREAT|O_WRONLY, 0666));
  ASSERT_EQ(-EPERM, ceph_mkdir(cmount, (dir + "/new").c_str(), 0777));
  ASSERT_EQ(-EPERM, ceph_mknod(cmount, (dir + "/new").c_str(),
                               S_IFIFO|0666, 0));
  ASSERT_EQ(-EPERM, ceph_symlink(cmount, "target", (dir + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_link(cmount, outside.c_str(),
                              (dir + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, outside.c_str(),
                                (dir + "/new").c_str()));

  // nor removed, nor renamed
  ASSERT_EQ(-EPERM, ceph_unlink(cmount, file.c_str()));
  ASSERT_EQ(-EPERM, ceph_rmdir(cmount, subdir.c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, file.c_str(),
                                (dir + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, file.c_str(),
                                (top + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, outside.c_str(), file.c_str()));

  // the directory itself does not change either
  ASSERT_EQ(-EPERM, ceph_rmdir(cmount, empty.c_str()));
  ASSERT_EQ(-EPERM, ceph_rename(cmount, dir.c_str(), (top + "/new").c_str()));
  ASSERT_EQ(-EPERM, ceph_chmod(cmount, dir.c_str(), 0700));
  ASSERT_EQ(-EPERM, ceph_setxattr(cmount, dir.c_str(), "user.test", "x", 1,
                                  0));
  ASSERT_EQ(-EPERM, ceph_setxattr(cmount, dir.c_str(), "ceph.quota.max_files",
                                  "10", 2, 0));

  // the flag is that of the directory: what it holds is not immutable
  ASSERT_FALSE(is_immutable(cmount, file));
  int fd = ceph_open(cmount, file.c_str(), O_WRONLY, 0);
  ASSERT_LE(0, fd);
  ASSERT_EQ(4, ceph_write(cmount, fd, "DATA", 4, 0));
  ASSERT_EQ(0, ceph_close(cmount, fd));
  ASSERT_EQ(0, ceph_chmod(cmount, file.c_str(), 0600));
  create_file(cmount, subdir + "/file");
  ASSERT_EQ(0, ceph_unlink(cmount, (subdir + "/file").c_str()));

  // a snapshot does not change the directory
  ASSERT_EQ(0, ceph_mksnap(cmount, dir.c_str(), "snap", 0755, nullptr, 0));
  ASSERT_EQ(0, ceph_rmsnap(cmount, dir.c_str(), "snap"));

  ASSERT_EQ(0, set_immutable(cmount, empty, "0"));
  ASSERT_EQ(0, ceph_rmdir(cmount, empty.c_str()));
  ASSERT_EQ(0, set_immutable(cmount, dir, "0"));
  ASSERT_EQ(0, ceph_rename(cmount, outside.c_str(), (dir + "/new").c_str()));
  ASSERT_EQ(0, ceph_unlink(cmount, (dir + "/new").c_str()));
  ASSERT_EQ(0, ceph_unlink(cmount, file.c_str()));
  ASSERT_EQ(0, ceph_rmdir(cmount, subdir.c_str()));
  ASSERT_EQ(0, ceph_rmdir(cmount, dir.c_str()));
  ASSERT_EQ(0, ceph_rmdir(cmount, top.c_str()));
  ceph_shutdown(cmount);
}

// The flag set by one client stops the writes of another, that has the file
// open already.
TEST(LibCephFS, ImmutableOtherClient) {
  struct ceph_mount_info *admin = mount_as(0, 0);
  struct ceph_mount_info *writer = mount_as(0, 0);
  std::string dir = make_test_dir(admin, "other");
  std::string file = dir + "/file";
  char buf[4];

  create_file(admin, file);

  // a client that only wants caps that the flag denies
  int wfd = ceph_open(writer, file.c_str(), O_WRONLY, 0);
  ASSERT_LE(0, wfd);
  ASSERT_EQ(4, ceph_write(writer, wfd, "DATA", 4, 0));

  ASSERT_EQ(0, set_immutable(admin, file, "1"));
  ASSERT_EQ(-EPERM, ceph_write(writer, wfd, "more", 4, 0));
  ASSERT_EQ(-EPERM, ceph_unlink(writer, file.c_str()));
  ASSERT_TRUE(is_immutable(writer, file));

  // what it wrote before the flag was flushed before the flag was set
  int fd = ceph_open(admin, file.c_str(), O_RDONLY, 0);
  ASSERT_LE(0, fd);
  ASSERT_EQ(4, ceph_read(admin, fd, buf, sizeof(buf), 0));
  ASSERT_EQ(0, memcmp(buf, "DATA", 4));
  ASSERT_EQ(0, ceph_close(admin, fd));

  ASSERT_EQ(0, set_immutable(admin, file, "0"));
  ASSERT_EQ(4, ceph_write(writer, wfd, "more", 4, 0));
  ASSERT_EQ(0, ceph_close(writer, wfd));

  ASSERT_EQ(0, ceph_unlink(writer, file.c_str()));
  ASSERT_EQ(0, ceph_rmdir(admin, dir.c_str()));
  ceph_shutdown(writer);
  ceph_shutdown(admin);
}

TEST(LibCephFS, ImmutablePermissions) {
  struct ceph_mount_info *admin = mount_as(0, 0);
  struct ceph_mount_info *user = mount_as(1234, 1234);
  std::string dir = make_test_dir(admin, "perm");
  std::string file = dir + "/file";
  std::string symlink = dir + "/symlink";
  std::string fifo = dir + "/fifo";

  // the owner of a file is not enough to change its flag
  create_file(user, file);
  ASSERT_EQ(-EPERM, set_immutable(user, file, "1"));
  ASSERT_FALSE(is_immutable(admin, file));

  ASSERT_EQ(0, set_immutable(admin, file, "1"));
  ASSERT_TRUE(is_immutable(user, file));
  ASSERT_EQ(-EPERM, set_immutable(user, file, "0"));
  ASSERT_EQ(-EPERM, ceph_removexattr(user, file.c_str(), IMMUTABLE));
  ASSERT_EQ(-EPERM, ceph_unlink(user, file.c_str()));
  ASSERT_TRUE(is_immutable(admin, file));
  ASSERT_EQ(0, set_immutable(admin, file, "0"));

  // the value is a boolean
  ASSERT_EQ(-EINVAL, set_immutable(admin, file, "immutable"));
  ASSERT_FALSE(is_immutable(admin, file));

  // only files and directories can be immutable
  ASSERT_EQ(0, ceph_symlink(admin, "file", symlink.c_str()));
  ASSERT_EQ(-EINVAL, ceph_lsetxattr(admin, symlink.c_str(), IMMUTABLE, "1", 1,
                                    0));
  ASSERT_EQ(0, ceph_mknod(admin, fifo.c_str(), S_IFIFO|0666, 0));
  ASSERT_EQ(-EINVAL, set_immutable(admin, fifo, "1"));

  ASSERT_EQ(0, ceph_unlink(admin, fifo.c_str()));
  ASSERT_EQ(0, ceph_unlink(admin, symlink.c_str()));
  ASSERT_EQ(0, ceph_unlink(user, file.c_str()));
  ASSERT_EQ(0, ceph_rmdir(admin, dir.c_str()));
  ceph_shutdown(user);
  ceph_shutdown(admin);
}
