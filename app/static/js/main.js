/* Sistema de Aspirantes Docentes — Universidad de Caldas */

// Auto-hide alerts after 5s
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.alert:not(.alert-info):not(.alert-warning)').forEach(el => {
    setTimeout(() => {
      el.style.transition = 'opacity .5s';
      el.style.opacity = '0';
      setTimeout(() => el.remove(), 500);
    }, 5000);
  });

  // Tooltip init (Bootstrap)
  document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(el => {
    new bootstrap.Tooltip(el);
  });

  // Confirm on destructive actions
  document.querySelectorAll('[data-confirm]').forEach(btn => {
    btn.addEventListener('click', e => {
      if (!confirm(btn.dataset.confirm)) e.preventDefault();
    });
  });
});
