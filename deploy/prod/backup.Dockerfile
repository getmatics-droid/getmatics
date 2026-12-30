# Database backups: the same Postgres version as the server, plus rclone for the copy
# off the server and the failure alert.
FROM rclone/rclone:1 AS rclone
FROM postgres:16
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY backup.sh /usr/local/bin/backup.sh
ENTRYPOINT ["sh", "/usr/local/bin/backup.sh"]
CMD ["loop"]
